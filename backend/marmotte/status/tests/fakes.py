"""Test doubles of the web runtime: a boot clock, probes and a go2rtc whose answers a test sets, and live statuses."""

from pathlib import Path

from marmotte.common.boot import BootReading
from marmotte.common.enums import CameraStatus
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import DayNight
from marmotte.common.enums import NetworkLink
from marmotte.common.enums import WifiBand
from marmotte.common.live_status import LIVE_STATUS_FILE_NAME
from marmotte.common.live_status import LiveStatus
from marmotte.common.live_status import write_live_status
from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.utils.ircut import IrCutError
from marmotte.live.utils.live_sessions import LiveSessions
from marmotte.network.utils.watcher import NetworkStatus
from marmotte.status.runtime import WebRuntime
from marmotte.status.runtime import set_runtime
from marmotte.status.utils.mic_test import MicTester

UPTIME_S = 100.0
"""Seconds since the boot on the clock of the tests: the wait for the start-up (120 s) is not over."""

HOP_OFFSETS_S = (2.0, 1.5, 1.0, 0.5, 0.0)
"""How long before the status each of the default hops of ``make_live`` was heard, oldest first: the last 2 seconds."""


class FakeBootClock:
    """A boot clock that says what the test sets: change ``boot_id`` or ``uptime_s`` between two readings."""

    def __init__(self, boot_id: str = "b", uptime_s: float = 0.0) -> None:
        self.boot_id = boot_id
        self.uptime_s = uptime_s

    def read(self) -> BootReading:
        return BootReading(boot_id=self.boot_id, uptime_s=self.uptime_s)


class FakeCameraProbe:
    """A camera probe that says what the test sets: change ``value`` between two calls."""

    def __init__(self, status: CameraStatus = CameraStatus.OK) -> None:
        self.value = status
        self.image_age_s: float | None = None

    def status(self) -> CameraStatus:
        return self.value

    def last_image_age_s(self) -> float | None:
        return self.image_age_s


class FakeIrCutFilter:
    """An IR-cut filter that keeps the positions it was given, and fails once when the test says so."""

    def __init__(self) -> None:
        self.applied: list[DayNight] = []
        """The positions set, in order; a call that failed is not in it."""
        self.fail_next = False
        """Whether the next ``apply`` raises an ``IrCutError``: it is put back to false by that call."""

    def apply(self, day_night: DayNight) -> None:
        if self.fail_next:
            self.fail_next = False
            raise IrCutError("pinctrl failed")
        self.applied.append(day_night)


class FakeProbe:
    """A network probe that says what the test sets: change ``value``, ``link``… between two calls."""

    def __init__(
        self,
        status: ComponentStatus = ComponentStatus.OK,
        link: NetworkLink = NetworkLink.ETHERNET,
        ssid: str | None = None,
        band: WifiBand | None = None,
        internet_lost: bool = False,
    ) -> None:
        self.value = status
        self.link = link
        self.ssid = ssid
        self.band = band
        self.internet_lost = internet_lost

    def status(self) -> NetworkStatus:
        return NetworkStatus(self.value, self.link, self.ssid, self.band, self.internet_lost)


def make_runtime(
    boot_clock: FakeBootClock | None = None,
    camera: FakeCameraProbe | None = None,
    network: FakeProbe | None = None,
    tester: MicTester | None = None,
    go2rtc: FakeGo2rtc | None = None,
    ircut: FakeIrCutFilter | None = None,
) -> WebRuntime:
    """Build a runtime of doubles: the boot ``b`` at 0 s, camera and network ``ok``, a new noise test, a fake go2rtc.

    It has a fake IR-cut filter and no camera watcher: a test that needs one sets ``camera_watcher`` on the runtime.
    """
    go2rtc = FakeGo2rtc() if go2rtc is None else go2rtc
    return WebRuntime(
        boot_clock=FakeBootClock() if boot_clock is None else boot_clock,
        camera=FakeCameraProbe() if camera is None else camera,
        network=FakeProbe() if network is None else network,
        tester=MicTester() if tester is None else tester,
        go2rtc=go2rtc,
        live_sessions=LiveSessions(go2rtc),
        ircut=FakeIrCutFilter() if ircut is None else ircut,
    )


def install_runtime(
    uptime_s: float = UPTIME_S,
    camera: FakeCameraProbe | None = None,
    network: FakeProbe | None = None,
    go2rtc: FakeGo2rtc | None = None,
) -> WebRuntime:
    """Install the runtime of doubles the web service uses for the test: the boot ``b`` at ``uptime_s``, everything ok.

    The tests clear it after each one (``conftest.py``). It is returned, so that a test can read or move what it holds.
    """
    runtime = make_runtime(FakeBootClock(uptime_s=uptime_s), camera, network, go2rtc=go2rtc)
    set_runtime(runtime)
    return runtime


def make_live(
    uptime_s: float,
    *,
    boot_id: str = "b",
    pid: int = 1234,
    listening_s: float = 600.0,
    level_db: float = -40.0,
    floor_db: float = -60.0,
    mic_silent: bool = False,
) -> LiveStatus:
    """A live status written at ``uptime_s`` by a detection that hears a real signal: the micro is ``ok``."""
    return LiveStatus(
        pid=pid,
        boot_id=boot_id,
        uptime_s=uptime_s,
        listening_s=listening_s,
        level_db=level_db,
        floor_db=floor_db,
        mic_silent=mic_silent,
        recent=tuple((uptime_s - offset_s, level_db) for offset_s in HOP_OFFSETS_S),
    )


def write_live(run_dir: Path, live: LiveStatus) -> None:
    """Write ``live`` where the web service reads the live status of the detection."""
    write_live_status(run_dir / LIVE_STATUS_FILE_NAME, live)
