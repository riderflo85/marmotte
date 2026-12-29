"""What the web service holds in memory between two requests: its clocks, its watchers, go2rtc and the last state.

One ``WebRuntime`` serves the whole process. The requests and the loop of the web (a thread of the same process) share
it: the noise test is started by a request and followed by the loop, the camera watcher and the certificate watcher
(tasks of the same process) keep the state of the camera and of the certificate that the requests and the loop read, the
network watcher does the same for the network and changes it for the requests and the reset button, and
the state built by the loop is read by the requests and by the event stream.
"""

import asyncio
import logging
import shutil
import threading
from collections.abc import Awaitable
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field
from functools import partial
from pathlib import Path
from urllib.parse import urlsplit

from asgiref.sync import sync_to_async
from django.conf import settings
from django.utils import timezone

from marmotte.base.utils.errors import ActionRefused
from marmotte.climate.utils.sensor import HwmonSensor
from marmotte.climate.utils.simulated import SimulatedSensor
from marmotte.climate.utils.watcher import SIMULATED_POLL_S
from marmotte.climate.utils.watcher import ClimateWatcher
from marmotte.common.boot import BootClock
from marmotte.common.boot import BootReading
from marmotte.common.boot import make_boot_clock
from marmotte.common.enums import DayNight
from marmotte.common.enums import NotificationKind
from marmotte.common.live_status import LIVE_STATUS_FILE_NAME
from marmotte.common.live_status import LiveStatus
from marmotte.common.live_status import fresh_live_status
from marmotte.common.live_status import read_live_status
from marmotte.common.reset_button import read_reset_button
from marmotte.common.reset_button import simulated_reset_button
from marmotte.common.round_status import ROUND_STATUS_FILE_NAME
from marmotte.common.round_status import is_round_recent
from marmotte.common.round_status import read_round_status
from marmotte.live.utils.camera_repair import make_relaunch
from marmotte.live.utils.camera_watch import CameraWatcher
from marmotte.live.utils.camera_watch import read_camera_on_demand
from marmotte.live.utils.go2rtc import Go2rtcApi
from marmotte.live.utils.go2rtc import Go2rtcClient
from marmotte.live.utils.ircut import IrCutFilter
from marmotte.live.utils.ircut import make_ircut_filter
from marmotte.live.utils.live_sessions import LiveSessions
from marmotte.modes.models import ModeState
from marmotte.modes.utils.machine import in_service
from marmotte.naming.utils.certificate import CertificateWatcher
from marmotte.naming.utils.certificate import make_certificate_watcher
from marmotte.naming.utils.infomaniak import API_URL
from marmotte.naming.utils.infomaniak import InfomaniakClient
from marmotte.naming.utils.name_watch import NameWatcher
from marmotte.nest.utils.button_watch import ResetButtonWatcher
from marmotte.nest.utils.reset import reset_nest
from marmotte.network.constants import FAREWELL_POLL_S
from marmotte.network.constants import FAREWELL_S
from marmotte.network.utils.command import run_command
from marmotte.network.utils.control import InternetProbe
from marmotte.network.utils.control import NetworkControl
from marmotte.network.utils.internet import TcpInternetProbe
from marmotte.network.utils.nmcli import NmcliControl
from marmotte.network.utils.simulated import SimulatedInternetProbe
from marmotte.network.utils.simulated import SimulatedNetworkControl
from marmotte.network.utils.watcher import NetworkWatcher
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.queue import is_sending
from marmotte.status.schemas import StateOut
from marmotte.status.utils.failure_watch import FailureWatch
from marmotte.status.utils.mic_test import MicTester
from marmotte.status.utils.probes import CameraProbe
from marmotte.status.utils.probes import NetworkProbe
from marmotte.status.utils.reboot import make_reboot
from marmotte.status.utils.systemctl import SystemctlFailed
from marmotte.status.utils.systemctl import systemctl

logger = logging.getLogger(__name__)


async def _no_reboot() -> None:
    """The reboot of a runtime that was given none: it fails, so that no test reboots the machine."""
    raise SystemctlFailed("This runtime has no way to reboot")


@dataclass
class WebRuntime:
    """The clocks, the probes, go2rtc, the noise test and the last state of the web service."""

    boot_clock: BootClock
    """Source of the boot readings: the system's, or the simulated one."""
    camera: CameraProbe
    """Way to know whether the camera works: the camera watcher, which reads go2rtc."""
    network: NetworkProbe
    """Way to know whether the network works: the network watcher."""
    tester: MicTester
    """The noise test of the micro."""
    go2rtc: Go2rtcApi
    """The API of go2rtc, for the relay of the live."""
    ircut: IrCutFilter
    """The IR-cut filter of the camera: the one of the board on the Pi, a simulated one on the PC."""
    live_sessions: LiveSessions
    """Which devices may have a live open, and the restart of go2rtc that cuts one of them."""
    reset_button: ResetButtonWatcher | None = None
    """The watcher of the hidden reset button; ``None`` when there is none to read (no simulation, no ``pinctrl``)."""
    network_watcher: NetworkWatcher | None = None
    """The watcher of the network, the same object as ``network``, for the routes and the task; ``None`` in some
    tests."""
    camera_watcher: CameraWatcher | None = None
    """The watcher that the task of the web service runs; ``None`` when nothing watches the camera (some tests)."""
    certificate_watcher: CertificateWatcher | None = None
    """The watcher of the certificate that is served; ``None`` when there is none to watch (an address in http)."""
    name_watcher: NameWatcher | None = None
    """The watcher that keeps the name on the address of the Pi; ``None`` without a DNS zone, and in simulation."""
    climate: ClimateWatcher | None = None
    """The measures of the room and of the chip of the Pi; ``None`` in some tests."""
    failures: FailureWatch = field(default_factory=FailureWatch)
    """The failures of the watched parts, fed by the loop of the web."""
    latest_state: StateOut | None = None
    """The last state built by the loop of the web; ``None`` until it has built one."""
    latest_at_s: float | None = None
    """When ``latest_state`` was built, on ``time.monotonic()`` of this process; ``None`` with it."""
    applied_day_night: DayNight | None = None
    """The position the loop of the web last set on the filter; ``None`` until it did, so its first round sets one."""
    reboot: Callable[[], Awaitable[None]] = _no_reboot
    """Way to restart the Pi, for the route; raises ``SystemctlFailed``."""
    reboot_asked: BootReading | None = None
    """When the last accepted reboot was asked, ``None`` before one and after a failed one."""


_runtime: WebRuntime | None = None
"""The runtime of the process, built at the first ``get_runtime()``."""
_runtime_lock = threading.Lock()
"""Covers the creation and the replacement of ``_runtime``."""


def make_name_watcher(go2rtc: Go2rtcApi) -> NameWatcher | None:
    """Return the watcher of the name of the app in ``settings.DNS_ZONE``; ``None`` without a zone, and in simulation.

    The name it keeps is the host of ``settings.APP_URL`` without the zone (``sentinelle``): the settings refuse a host
    that is not a sub-name of the zone. A new IPv4 address restarts go2rtc, and a name left out of date is told to the
    parents by a notification, queued in a thread (it writes to the database).
    """
    if not settings.DNS_ZONE or settings.SIMULATION:
        return None
    host = urlsplit(settings.APP_URL).hostname or ""

    async def notify() -> None:
        await sync_to_async(enqueue)(NotificationKind.NAME_NOT_UPDATED, timezone.now())

    return NameWatcher(
        InfomaniakClient(settings.DNS_ZONE, settings.DNS_CREDENTIALS),
        host.removesuffix(f".{settings.DNS_ZONE}"),
        host=host,
        on_change=go2rtc.restart,
        notify=notify,
    )


async def read_in_service() -> bool:
    """Whether the parents have launched the Sieste (its countdown included) or the silent watch."""
    return await sync_to_async(lambda: in_service(ModeState.load().snapshot()))()


async def read_probe_hosts() -> list[str]:
    """Return the servers the internet test tries: Infomaniak's with a zone, and those of the valid subscriptions."""

    def endpoints() -> list[str]:
        valid = PushSubscription.objects.filter(invalid_at__isnull=True, phone__revoked_at__isnull=True)
        return list(valid.values_list("endpoint", flat=True))

    urls = await sync_to_async(endpoints)()
    if settings.DNS_ZONE:
        urls.append(API_URL)
    return sorted({host for url in urls if (host := urlsplit(url).hostname)})


def make_network_watcher(simulation: bool, run_dir: Path, boot_clock: BootClock) -> NetworkWatcher:
    """Return the watcher of the network: on the simulated one in simulation, else on the one of the Pi."""
    control: NetworkControl
    internet: InternetProbe
    if simulation:
        control, internet = SimulatedNetworkControl(run_dir), SimulatedInternetProbe(run_dir)
    else:
        control, internet = NmcliControl(run_command, run_dir), TcpInternetProbe(read_probe_hosts)
    return NetworkWatcher(control, internet, boot_clock, run_dir, read_in_service)


def make_reset_button(
    boot_clock: BootClock,
    live_sessions: LiveSessions,
    network_watcher: NetworkWatcher | None = None,
    sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
) -> ResetButtonWatcher | None:
    """Return the watcher of the hidden button: the simulated one in simulation, the one of the Pi where ``pinctrl`` is.

    ``None`` elsewhere. A wipe cuts the live of the removed devices, then erases the Wi-Fi networks, with a nest or
    without, once the goodbyes have left or after ``FAREWELL_S``. During a maintenance it is ignored, and logged.
    """
    if settings.SIMULATION:
        read = simulated_reset_button(settings.RUN_DIR)
    elif shutil.which("pinctrl"):
        read = read_reset_button
    else:
        logger.warning("No pinctrl: the reset button is not watched, holding it erases nothing")
        return None

    async def reset() -> None:
        try:
            removed = await sync_to_async(reset_nest)(boot_clock.read())
        except ActionRefused:
            logger.warning("Reset button held during a maintenance: nothing is erased")
            return
        # Once the wipe is committed. Without a nest nothing was removed: no live to cut, nobody to tell.
        if removed:
            live_sessions.cut(removed)
        if network_watcher is None:
            return
        if removed:
            # The goodbyes leave through the networks about to be erased.
            deadline_s = boot_clock.read().uptime_s + FAREWELL_S
            failure_logged = False
            while boot_clock.read().uptime_s < deadline_s:
                try:
                    if not await sync_to_async(is_sending)(NotificationKind.NEST_ERASED):
                        break
                except Exception:
                    # A locked database must not keep the Wi-Fi networks of an erased nest.
                    if not failure_logged:
                        failure_logged = True
                        logger.exception("The goodbyes could not be looked at before the networks are wiped")
                await sleep(FAREWELL_POLL_S)
        await network_watcher.wipe()

    return ResetButtonWatcher(read, reset)


def _create_runtime() -> WebRuntime:
    """Build the runtime of the settings: simulated clock and network on the PC in simulation, real ones otherwise.

    Where ``nmcli`` cannot be run, the network stays ``unknown``.

    The camera is the same watcher of go2rtc in both cases: on the PC go2rtc runs a fake camera that follows the
    simulation file. The IR-cut filter is simulated in simulation, and the one of the board otherwise. The certificate
    is the simulated one in simulation, and the one served at the address of the app otherwise. The name is kept only
    with a DNS zone, outside simulation. The sensor of the climate is simulated in simulation.
    """
    go2rtc = Go2rtcClient(settings.GO2RTC_URL)
    live_sessions = LiveSessions(go2rtc)
    restart_go2rtc = partial(systemctl, run_command, "restart", "--no-block", "go2rtc.service")
    relaunch = make_relaunch(go2rtc, restart_go2rtc, simulation=settings.SIMULATION)
    watcher = CameraWatcher(go2rtc, read_camera_on_demand, relaunch=relaunch)
    boot_clock = make_boot_clock(settings.SIMULATION, settings.RUN_DIR)
    climate = (
        ClimateWatcher(SimulatedSensor(settings.RUN_DIR), boot_clock, every_s=SIMULATED_POLL_S)
        if settings.SIMULATION
        else ClimateWatcher(HwmonSensor(), boot_clock)
    )
    network_watcher = make_network_watcher(settings.SIMULATION, settings.RUN_DIR, boot_clock)
    return WebRuntime(
        boot_clock=boot_clock,
        camera=watcher,
        network=network_watcher,
        network_watcher=network_watcher,
        tester=MicTester(),
        go2rtc=go2rtc,
        ircut=make_ircut_filter(settings.SIMULATION),
        live_sessions=live_sessions,
        reset_button=make_reset_button(boot_clock, live_sessions, network_watcher),
        camera_watcher=watcher,
        certificate_watcher=make_certificate_watcher(
            settings.SIMULATION, settings.RUN_DIR, settings.APP_URL, boot_clock
        ),
        name_watcher=make_name_watcher(go2rtc),
        climate=climate,
        reboot=make_reboot(settings.SIMULATION, settings.RUN_DIR, run_command),
    )


def get_runtime() -> WebRuntime:
    """Return the runtime of the process, built at the first call from ``settings.SIMULATION`` and ``settings.RUN_DIR``.

    The lock makes two requests that arrive together build it once, so that they share one noise test.
    """
    global _runtime
    with _runtime_lock:
        if _runtime is None:
            _runtime = _create_runtime()
        return _runtime


def set_runtime(runtime: WebRuntime | None) -> None:
    """Replace the runtime of the process by ``runtime``; ``None`` forgets it, so the next call builds a new one.

    For the tests, which install a runtime of doubles and leave none behind.
    """
    global _runtime
    with _runtime_lock:
        _runtime = runtime


def read_live(runtime: WebRuntime, boot: BootReading) -> LiveStatus | None:
    """Read the live status of the detection from the run folder; ``None`` if the detection is not running.

    Only a status written during this boot, at most ``LIVE_STATUS_MAX_AGE_S`` before ``boot``, counts
    (``fresh_live_status``). The folder is the one of ``settings.RUN_DIR``, read now; ``runtime`` is not used yet, it
    keeps the call the same for every reader of the state.
    """
    return fresh_live_status(read_live_status(settings.RUN_DIR / LIVE_STATUS_FILE_NAME), boot)


def is_sending_working(boot: BootReading) -> bool:
    """Whether the notifications service succeeded a round a few seconds before ``boot`` (``is_round_recent``)."""
    return is_round_recent(read_round_status(settings.RUN_DIR / ROUND_STATUS_FILE_NAME), boot)
