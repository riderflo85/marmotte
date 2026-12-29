"""The network watcher: follows the network of the Pi and drives its Wi-Fi, in a task of the web service.

A round reads the network, asks ``decide`` what to do and starts an operation. An operation changes the network in its
own ``asyncio`` task, one at a time: whoever starts one tests and fills ``_operation`` with nothing awaited in between.
A round whose reading is older than the start or the end of an operation decides nothing. A password is only ever given
to the ``NetworkControl``: never logged, never kept.
"""

import asyncio
import logging
from collections.abc import Awaitable
from collections.abc import Callable
from collections.abc import Coroutine
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.boot import BootClock
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import NetworkLink
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import WifiBand
from marmotte.common.log_limit import LogLimiter
from marmotte.network.constants import CONNECTING_GRACE_S
from marmotte.network.constants import ETHERNET_INTERFACE
from marmotte.network.constants import INTERNET_LOST_TESTS
from marmotte.network.constants import INTERNET_POLL_S
from marmotte.network.constants import JOIN_DELAY_S
from marmotte.network.constants import JOIN_TIMEOUT_S
from marmotte.network.constants import KNOWN_TRIES_S
from marmotte.network.constants import KNOWN_TRY_S
from marmotte.network.constants import NETWORK_POLL_S
from marmotte.network.constants import SETUP_SEARCH_POLL_S
from marmotte.network.constants import WIFI_INTERFACE
from marmotte.network.utils.control import InternetProbe
from marmotte.network.utils.control import JoinReason
from marmotte.network.utils.control import NetworkControl
from marmotte.network.utils.control import NetworkReading
from marmotte.network.utils.control import NetworkUnavailable
from marmotte.network.utils.control import SavedNetwork
from marmotte.network.utils.decide import CableState
from marmotte.network.utils.decide import NetworkAction
from marmotte.network.utils.decide import NetworkMemory
from marmotte.network.utils.decide import NetworkView
from marmotte.network.utils.decide import WifiState
from marmotte.network.utils.decide import decide
from marmotte.network.utils.decide import opened
from marmotte.network.utils.memory import read_memory
from marmotte.network.utils.memory import write_memory
from marmotte.network.utils.nearby import AccessPoint
from marmotte.network.utils.nearby import NearbyNetwork
from marmotte.network.utils.nearby import group_access_points

logger = logging.getLogger(__name__)

CONNECTING_POLL_S = 1.0
"""Time between two readings while an opening waits for a connection being made."""


@dataclass(frozen=True)
class NetworkStatus:
    """The network as the state of the babyphone shows it."""

    status: ComponentStatus
    """``OK`` when connected with the setup Wi-Fi closed, ``UNKNOWN`` before the first reading."""
    link: NetworkLink
    """How the babyphone is reached."""
    ssid: str | None
    """Name of the Wi-Fi the Pi has joined, whatever the link."""
    band: WifiBand | None
    """Band of that Wi-Fi."""
    internet_lost: bool = False
    """``True`` once ``INTERNET_LOST_TESTS`` tests of the rounds in a row failed on ``link``, the Ethernet cable or
    the Wi-Fi, until one succeeds or the link or its network changes. Never ``True`` when the network is unknown,
    on the setup Wi-Fi, without a link, or without the profile of the setup Wi-Fi (nothing is tested then).
    """


@dataclass(frozen=True)
class JoinFailure:
    """The last network a parent chose that could not be used."""

    ssid: str
    """Name of the network."""
    reason: JoinReason
    """Why it could not be used."""


class NetworkWatcher:
    """Follows the network through ``control``, round after round, and runs one operation at a time on it.

    Without the profile of the setup Wi-Fi it only reads. ``in_service`` says whether the parents have launched the
    sieste or the monitoring; ``sleep`` is injected so that a test never waits.
    """

    name = "network watcher"
    """What the task that runs it calls it in its log."""
    every_s = NETWORK_POLL_S
    """Seconds between two rounds."""

    def __init__(
        self,
        control: NetworkControl,
        internet: InternetProbe,
        boot_clock: BootClock,
        run_dir: Path,
        in_service: Callable[[], Awaitable[bool]],
        sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
    ) -> None:
        self._control = control
        self._internet = internet
        self._boot_clock = boot_clock
        self._run_dir = run_dir
        self._in_service = in_service
        self._sleep = sleep
        self._limiter = LogLimiter(clock=self._now)
        self._operation: asyncio.Task[None] | None = None
        """The operation that runs, ``None`` when none does."""
        self._scan: asyncio.Task[None] | None = None
        """The last operation started by ``scan``."""
        self._background: asyncio.Task[None] | None = None
        """The last search the watcher started by itself on the open setup Wi-Fi."""
        self._started = 0
        """Operations started so far."""
        self._ended = 0
        """Operations ended so far."""
        self._warned_not_ready = False
        self._restoring = False
        """Whether the running operation is giving the radio back: nothing cancels it then."""
        self._reset()

    def _reset(self) -> None:
        """Forget everything seen."""
        self._boot_id: str | None = None
        """Boot of what is remembered, ``None`` before the first round."""
        self._memory = NetworkMemory(boot_id="")
        """What ``decide`` remembers."""
        self._prepared = False
        """Whether the preparation of the first round succeeded."""
        self._reading: NetworkReading | None = None
        """The last reading, ``None`` when the network is unknown."""
        self._cable_online: bool | None = None
        """What the last test through the cable said, ``None`` before it."""
        self._cable_tested_at: float | None = None
        self._wifi_online: bool | None = None
        """What the last test through the Wi-Fi ``_wifi_ssid`` said, ``None`` before it, and again when a cable
        appears after a test made without one.
        """
        self._wifi_alone = False
        """Whether that test was made without a cable."""
        self._used: tuple[NetworkLink, str | None] | None = None
        """The link whose failed tests are counted, with its network when it is the Wi-Fi."""
        self._failures = 0
        """Tests of the rounds failed in a row on ``_used``."""
        self._said_lost = False
        """Whether the loss of internet was logged, and not yet its return."""
        self._wifi_ssid: str | None = None
        self._wifi_tested_at: float | None = None
        self._last_phone_s: float | None = None
        self._last_touch_s: float | None = None
        self._points: list[AccessPoint] = []
        """The access points listed to the parent: those of the last search but the watcher's own."""
        self._unpublished: list[AccessPoint] | None = None
        """The points of the search the watcher makes by itself, for a parent who takes it over."""
        self._known_seen: bool | None = None
        """What the searches of this opening of the setup Wi-Fi say (``NetworkView.known_seen``)."""
        self._setup_searched_at: float | None = None
        """Last search of this opening, or the first reading of it; ``None`` with the setup Wi-Fi closed."""
        self._setup_search_failed = False
        """Whether the last of these searches failed: a run of failures is logged once."""
        self._setup_said: tuple[int, bool | None] | None = None
        """The phones counted and ``_known_seen`` as last logged."""
        self._saved_names: set[str] = set()
        self._joining: str | None = None
        self._last_failure: JoinFailure | None = None

    # What the state and the routes read.

    def status(self) -> NetworkStatus:
        """Return the network as of the last reading."""
        reading = self._reading
        if reading is None:
            return NetworkStatus(ComponentStatus.UNKNOWN, NetworkLink.NONE, None, None)
        setup = reading.wifi == WifiState.SETUP
        joined = reading.wifi == WifiState.CONNECTED
        if setup:
            link = NetworkLink.SETUP
        elif joined and (not reading.ethernet or (self._cable_offline(reading) and self._wifi_online)):
            link = NetworkLink.WIFI
        elif reading.ethernet:
            link = NetworkLink.ETHERNET
        else:
            link = NetworkLink.NONE
        status = ComponentStatus.OK if not setup and (reading.ethernet or joined) else ComponentStatus.FAILED
        ssid, band = (reading.ssid, reading.band) if joined else (None, None)
        # The profile can go away after the count.
        lost = reading.setup_ready and self._failures >= INTERNET_LOST_TESTS
        return NetworkStatus(status, link, ssid, band, lost)

    @property
    def setup_open(self) -> bool:
        """Whether the setup Wi-Fi is open."""
        return self._reading is not None and self._reading.wifi == WifiState.SETUP

    @property
    def scanning(self) -> bool:
        """Whether a search asked by ``scan`` runs."""
        return self._operation is not None and self._operation is self._scan

    @property
    def joining(self) -> str | None:
        """The name of the network being tried."""
        return self._joining

    @property
    def last_failure(self) -> JoinFailure | None:
        """The last failed choice, until the next one or a connection."""
        return self._last_failure

    def nearby(self) -> list[NearbyNetwork]:
        """Return the networks of the last scan."""
        return group_access_points(self._points, self._saved_names)

    async def saved(self) -> list[SavedNetwork]:
        """Return the known networks; refuse with ``NETWORK_UNAVAILABLE`` when they cannot be read."""
        try:
            return await self._control.saved()
        except NetworkUnavailable as error:
            raise ActionRefused(RefusalCode.NETWORK_UNAVAILABLE, str(error)) from error

    # What the parents ask.

    def touch(self) -> None:
        """Note a gesture of a parent."""
        self._last_touch_s = self._now()

    def scan(self) -> None:
        """Start a search for the networks around, and return at once; nothing more while one runs."""
        self._require_ready()
        if self.scanning:
            return
        if self._operation is not None and self._operation is self._background:
            # The search the watcher is making is the one asked for.
            self._scan = self._operation
            if self._unpublished is not None:
                self._points = self._unpublished
            return
        self._scan = self._start(self._scan_around)

    async def choose(self, ssid: str, password: str | None, *, hidden: bool = False) -> bool:
        """Join a network (setup Wi-Fi open), and return ``True`` at once; else save it, and return ``False``."""
        self._require_ready()
        setup = self.setup_open
        await self._cancel_search()
        if setup:
            self._start(lambda: self._join(ssid, password, hidden))
            self._joining = ssid
            self._last_failure = None
            return True
        operation = self._start(lambda: self._save(ssid, password, hidden))
        self._last_failure = None
        await self._finish(operation)
        return False

    async def remove(self, network_id: str) -> bool:
        """Delete a saved network; ``False`` when there is no such network."""
        self._require_ready()
        network = next((network for network in await self.saved() if network.id == network_id), None)
        if network is None:
            return False
        if network.ssid == self.status().ssid:
            raise ActionRefused(RefusalCode.NETWORK_IN_USE, "the babyphone is on this network")
        await self._cancel_search()
        await self._finish(self._start(lambda: self._control.delete(network.profiles)))
        return True

    async def wipe(self) -> None:
        """Delete every saved network, then open the setup Wi-Fi unless the cable has internet. Never fails."""
        # No round yet, or forgotten. A network unknown for a moment is not a reason: the operation reads by itself.
        if self._boot_id is None:
            logger.warning("The networks could not be wiped: no round has run")
            return
        while self._operation is not None:
            await self._stop(self._operation)
        try:
            await self._finish(self._start(self._wipe_all))
        except ActionRefused as refusal:
            logger.warning("The networks could not be wiped: %s", refusal)

    # The task.

    async def tick(self) -> None:
        """Run one round: test, read, decide, and start the operation decided."""
        boot = self._boot_clock.read()
        if boot.boot_id != self._boot_id:
            self._start_over(boot.boot_id)
        marks = (self._started, self._ended)
        try:
            reading = await self._observe()
            if await self._test_due():
                reading = await self._observe()
            if reading.wifi == WifiState.SETUP:
                phones = await self._control.phones()
                if phones > 0:
                    self._last_phone_s = self._now()
                self._say_setup(phones)
        except NetworkUnavailable as error:
            self._lose(error)
            return
        in_service = await self._in_service()
        # Nothing is awaited from here: the check, the decision and the start of the operation are one step.
        if not reading.setup_ready:
            if not self._warned_not_ready:
                self._warned_not_ready = True
                logger.warning("The setup Wi-Fi does not exist: the network is left as it is")
            return
        if self._operation is not None or marks != (self._started, self._ended):
            return
        if not self._prepared:
            self._start(self._prepare)
            return
        if not reading.ethernet:
            cable = CableState.NONE
        else:
            cable = CableState.ONLINE if self._cable_online else CableState.OFFLINE
        view = NetworkView(
            self._now(),
            cable,
            reading.wifi,
            self._wifi_online,
            in_service,
            self._last_phone_s,
            self._last_touch_s,
            self._known_seen,
        )
        action, memory = decide(view, self._memory)
        self._keep(memory)
        if not memory.alternating:
            self._last_failure = None
        match action:
            case NetworkAction.OPEN_SETUP:
                self._start(self._open)
            case NetworkAction.SEARCH:
                self._start(self._search)
            case NetworkAction.WIFI_OFF:
                self._start(self._wifi_off)
            case NetworkAction.KEEP if reading.wifi == WifiState.SETUP and self._setup_search_due():
                self._unpublished = None
                self._background = self._start(self._search_around)

    def forget(self) -> None:
        """Cancel the operation, forget everything and fall back to ``unknown``."""
        self._cancel()
        self._reset()

    async def aclose(self) -> None:
        """Cancel the operation and wait for its end; the next start cleans up."""
        if self._operation is not None:
            await self._stop(self._operation)

    def _start_over(self, boot_id: str) -> None:
        """Start as a new process does, on the first round and after a simulated reboot."""
        self.forget()
        self._boot_id = boot_id
        self._memory = read_memory(self._run_dir, boot_id)

    def _now(self) -> float:
        return self._boot_clock.read().uptime_s

    def _keep(self, memory: NetworkMemory) -> None:
        """Keep the memory, and write it when it changes."""
        if memory != self._memory:
            self._memory = memory
            write_memory(self._run_dir, memory)

    def _lose(self, error: NetworkUnavailable) -> None:
        """Fall back to ``unknown``."""
        self._reading = None
        if self._limiter.allow("unavailable"):
            logger.warning("The network cannot be asked: %s", error)

    async def _observe(self) -> NetworkReading:
        """Read the network; the reading becomes the state unless an operation ended meanwhile."""
        ended = self._ended
        reading = await self._control.read()
        if ended == self._ended:
            self._reading = reading
            if not reading.ethernet:
                self._cable_online = self._cable_tested_at = None
            if reading.wifi != WifiState.CONNECTED or reading.ssid != self._wifi_ssid:
                self._wifi_online = self._wifi_ssid = self._wifi_tested_at = None
            # Else a dead cable would get the route moved to the Wi-Fi at its next test only, up to 30 s later.
            if reading.ethernet and self._wifi_alone:
                self._wifi_online = self._wifi_tested_at = None
                self._wifi_alone = False
            if reading.wifi != WifiState.SETUP:
                self._known_seen = self._setup_searched_at = None
            elif self._setup_searched_at is None:
                self._setup_searched_at = self._now()
            self._follow_link()
        return reading

    def _say_setup(self, phones: int) -> None:
        """Log what keeps the setup Wi-Fi open, at each change; no name and no address."""
        if (phones, self._known_seen) != self._setup_said:
            self._setup_said = (phones, self._known_seen)
            # A warning: under Uvicorn nothing below reaches the journal.
            logger.warning("Setup Wi-Fi: phones connected: %s, known network seen: %s", phones, self._known_seen)

    def _cable_offline(self, reading: NetworkReading) -> bool:
        """Whether a cable is there without internet, or not tested yet."""
        return reading.ethernet and not self._cable_online

    def _due(self, tested_at: float | None) -> bool:
        return tested_at is None or self._now() - tested_at >= INTERNET_POLL_S

    def _setup_search_due(self) -> bool:
        return self._setup_searched_at is not None and self._now() - self._setup_searched_at >= SETUP_SEARCH_POLL_S

    async def _test_due(self) -> bool:
        """Run the internet tests of a round that are due; return whether one ran."""
        reading = self._reading
        if reading is None or not reading.setup_ready:
            return False
        results: dict[NetworkLink, bool] = {}
        if reading.ethernet and self._due(self._cable_tested_at):
            self._cable_tested_at = self._now()
            self._cable_online = results[NetworkLink.ETHERNET] = await self._internet.reachable(ETHERNET_INTERFACE)
        # The Wi-Fi only matters while no cable has internet, and belongs to the operation that runs.
        if (
            self._operation is None
            and reading.wifi == WifiState.CONNECTED
            and (not reading.ethernet or self._cable_offline(reading))
            and self._due(self._wifi_tested_at)
        ):
            marks = (self._started, self._ended)
            # Without a cable the route is already the Wi-Fi: moving it could only fail the test for nothing.
            if reading.ethernet:
                online = await self._probe_wifi()
            else:
                online = await self._internet.reachable(WIFI_INTERFACE)
            if marks == (self._started, self._ended):
                self._note_wifi(reading.ssid, online, alone=not reading.ethernet)
                results[NetworkLink.WIFI] = online
        self._count(results)
        return bool(results)

    def _follow_link(self) -> None:
        """Start the count of failed tests again when the link used, or its network, is another."""
        # An unknown network is not another one.
        if self._reading is None:
            return
        status = self.status()
        used = (status.link, status.ssid if status.link == NetworkLink.WIFI else None)
        if used != self._used:
            self._used, self._failures = used, 0

    def _count(self, results: dict[NetworkLink, bool]) -> None:
        """Count the test of the link used among those of a round, and log a loss of internet and its end."""
        self._follow_link()
        # The link followed: an unknown network says ``none``, and the result of its test still counts.
        online = None if self._used is None else results.get(self._used[0])
        # An operation is changing the network: what was known stays.
        if online is None or self._operation is not None:
            return
        self._failures = 0 if online else self._failures + 1
        # No name of network in these lines. Kept across a change of link: one warning for one outage.
        if online and self._said_lost:
            self._said_lost = False
            # A warning too: under Uvicorn nothing below reaches the journal.
            logger.warning("The internet is back")
        elif self._failures >= INTERNET_LOST_TESTS and not self._said_lost:
            self._said_lost = True
            logger.warning("The internet is lost: no alert can leave")

    async def _probe_wifi(self) -> bool:
        """Put the route through the Wi-Fi, so that names resolve by it too, then test the internet through it."""
        try:
            await self._control.prefer_wifi(True)
        except NetworkUnavailable as error:
            # A failed test, not an unknown network: the decisions go on.
            if self._limiter.allow("prefer_wifi"):
                logger.warning("The route could not be put through the Wi-Fi: %s", error)
            return False
        return await self._internet.reachable(WIFI_INTERFACE)

    def _note_wifi(self, ssid: str | None, online: bool, *, alone: bool = False) -> None:
        self._wifi_ssid, self._wifi_online, self._wifi_tested_at = ssid, online, self._now()
        self._wifi_alone = alone

    async def _test_wifi(self, ssid: str | None) -> bool:
        """Test the internet through the joined Wi-Fi, for an operation."""
        online = await self._probe_wifi()
        self._note_wifi(ssid, online)
        return online

    # One operation at a time.

    def _require_ready(self) -> None:
        if self._reading is None or not self._reading.setup_ready:
            raise ActionRefused(RefusalCode.NETWORK_UNAVAILABLE, "the network cannot be changed")

    def _start(self, operation: Callable[[], Coroutine[Any, Any, None]]) -> asyncio.Task[None]:
        """Start an operation, or refuse with ``NETWORK_BUSY``. Nothing is awaited: the test and the fill are one."""
        if self._operation is not None:
            raise ActionRefused(RefusalCode.NETWORK_BUSY, "an operation is running on the network")
        self._started += 1
        task = asyncio.create_task(self._run(operation))
        self._operation = task
        # A callback and not a ``finally``: it also runs for a task cancelled before its first step.
        task.add_done_callback(self._end)
        return task

    async def _run(self, operation: Callable[[], Coroutine[Any, Any, None]]) -> None:
        """Run an operation, then read the state, unless it was cancelled."""
        try:
            await operation()
        except Exception:
            await self._refresh()
            raise
        await self._refresh()

    async def _refresh(self) -> None:
        try:
            self._saved_names = {network.ssid for network in await self._control.saved()}
            await self._observe()
        except NetworkUnavailable as error:
            self._lose(error)

    def _end(self, task: asyncio.Task[None]) -> None:
        self._operation = None
        self._joining = None
        self._ended += 1
        error = None if task.cancelled() else task.exception()
        if isinstance(error, NetworkUnavailable):
            if self._limiter.allow("operation"):
                logger.warning("An operation on the network failed: %s", error)
        elif error is not None and not isinstance(error, ActionRefused):
            logger.error("An operation on the network failed", exc_info=error)

    def _cancel(self) -> None:
        if self._operation is not None and not self._restoring:
            self._operation.cancel()

    async def _stop(self, operation: asyncio.Task[None]) -> None:
        """Cancel the running operation, unless it is giving the radio back, and wait for its end."""
        self._cancel()
        await asyncio.wait({operation})

    async def _cancel_search(self) -> None:
        """Make room for a parent, who never waits for a search: their own, or one of the watcher."""
        if self._operation is not None and self._operation in (self._scan, self._background):
            await self._stop(self._operation)

    async def _finish(self, operation: asyncio.Task[None]) -> None:
        """Wait for an operation that the caller, if it leaves, does not interrupt."""
        try:
            await asyncio.shield(operation)
        except asyncio.CancelledError:
            caller = asyncio.current_task()
            if caller is None or caller.cancelling():
                raise
            raise ActionRefused(RefusalCode.NETWORK_BUSY, "the operation was cancelled") from None
        except NetworkUnavailable as error:
            raise ActionRefused(RefusalCode.NETWORK_UNAVAILABLE, str(error)) from error

    # The operations.

    async def _prepare(self) -> None:
        """Clean up what a stopped web service left, and give the Wi-Fi back."""
        # A web service restarted must not cut a parent who is typing.
        self._last_touch_s = self._now()
        try:
            await self._control.delete(await self._control.unproven())
        except NetworkUnavailable as error:
            # Not a reason to stay unprepared: a delete that always fails would keep the setup Wi-Fi from opening.
            logger.warning("The unproven profiles could not be deleted: %s", error)
        await self._control.set_wifi(True)
        self._prepared = True

    def _remember_opening(self) -> None:
        self._keep(opened(self._memory, self._now()))

    async def _look_around(self) -> None:
        self._points = await self._control.scan(rescan=True)

    async def _open(self, *, searched: bool = False) -> None:
        """Open the setup Wi-Fi, unless a known network turns up; ``searched`` when a search was just made."""
        # Noted first: if what follows fails, the alternation opens it again.
        self._remember_opening()
        # The cable may have turned the Wi-Fi off.
        await self._control.set_wifi(True)
        if not searched:
            await self._look_around()
        reading = await self._observe()
        deadline = self._now() + CONNECTING_GRACE_S
        while reading.wifi == WifiState.CONNECTING and self._now() < deadline:
            await self._sleep(CONNECTING_POLL_S)
            reading = await self._observe()
        if reading.wifi == WifiState.CONNECTED:
            offline = self._cable_offline(reading)
            if offline and self._wifi_online is None:
                await self._test_wifi(reading.ssid)
            if not (offline and self._wifi_online is False):
                return
        # Again: the time the setup Wi-Fi stays open counts from its real opening.
        self._remember_opening()
        await self._control.open_setup()

    async def _search(self) -> None:
        """Look for a known network, and try the ones seen, strongest first."""
        if (await self._observe()).wifi == WifiState.SETUP:
            await self._control.close_setup()
        await self._control.set_wifi(True)
        await self._look_around()
        offline_names: set[str] = set()
        if await self._settled(offline_names):
            return
        saved = {network.ssid: network.profiles for network in await self._control.saved()}
        deadline = self._now() + KNOWN_TRIES_S
        for network in group_access_points(self._points, saved):
            left = deadline - self._now()
            if left <= 0:
                return
            if network.ssid not in saved or network.ssid in offline_names:
                continue
            await self._control.activate(saved[network.ssid], min(KNOWN_TRY_S, left))
            if await self._settled(offline_names):
                return

    async def _settled(self, offline_names: set[str]) -> bool:
        """Whether the Wi-Fi is on a network that will do: with internet when the cable has none."""
        reading = await self._observe()
        if reading.wifi != WifiState.CONNECTED or reading.ssid is None:
            return False
        if not self._cable_offline(reading):
            return True
        if reading.ssid not in offline_names and await self._test_wifi(reading.ssid):
            return True
        offline_names.add(reading.ssid)
        return False

    async def _wifi_off(self) -> None:
        """The cable has internet: it takes its route back and the radio goes off."""
        await self._control.prefer_wifi(False)
        await self._control.set_wifi(False)

    async def _join(self, ssid: str, password: str | None, hidden: bool) -> None:
        """Try the network chosen on the setup Wi-Fi, and open it again if it cannot be used."""
        created: tuple[str, ...] = ()
        old: tuple[str, ...] = ()
        searched = False
        reason: JoinReason | None
        try:
            await self._sleep(JOIN_DELAY_S)
            await self._control.close_setup()
            await self._look_around()
            searched = True
            saved = [network for network in await self._control.saved() if network.ssid == ssid]
            old = tuple(profile for network in saved for profile in network.profiles)
            if password is not None or not old:
                created = await self._control.create(ssid, password, hidden=hidden, proven=False)
            reason = await self._control.activate(created or old, JOIN_TIMEOUT_S)
            if reason is None and created:
                await self._control.prove(created)
        except NetworkUnavailable as error:
            logger.warning("The chosen network could not be tried: %s", error)
            reason = JoinReason.FAILED
        self._joining = None
        if reason is None:
            # Only now: a wrong password never destroys the network that worked.
            if created:
                await self._control.delete(old)
            reading = await self._observe()
            if not self._cable_offline(reading) or await self._test_wifi(ssid):
                return
            self._last_failure = JoinFailure(ssid, JoinReason.NO_INTERNET)
        else:
            self._last_failure = JoinFailure(ssid, reason)
            try:
                await self._control.delete(created)
            except NetworkUnavailable as error:
                # The next start of the web service deletes what is left.
                logger.warning("The profiles of the failed try could not be deleted: %s", error)
        await self._open(searched=searched)

    async def _save(self, ssid: str, password: str | None, hidden: bool) -> None:
        """Save a network without trying it."""
        if any(network.ssid == ssid for network in await self._control.saved()):
            raise ActionRefused(RefusalCode.NETWORK_KNOWN, "this network is already saved")
        await self._control.create(ssid, password, hidden=hidden, proven=True)

    async def _scan_around(self) -> None:
        """Search for the networks around, whatever the Wi-Fi is doing, and put it back as it was."""
        wifi = (await self._observe()).wifi
        if wifi == WifiState.SETUP:
            await self._search_around()
        elif wifi == WifiState.OFF:
            try:
                await self._control.set_wifi(True, join_known=False)
                await self._look_around()
            finally:
                # A cancel here would leave the Wi-Fi on without joining the known networks.
                self._restoring = True
                try:
                    await self._control.set_wifi(False)
                finally:
                    self._restoring = False
        else:
            await self._look_around()

    async def _search_around(self) -> None:
        """Search without closing the setup Wi-Fi, and note whether a known network is seen."""
        self._setup_searched_at = self._now()
        try:
            points = await self._control.scan(rescan=True)
            # Its own search does not move the list under the finger of a parent; an empty list has nothing to move.
            if self.scanning or not self._points:
                self._points = points
            else:
                self._unpublished = points
            saved = await self._control.saved()
        except NetworkUnavailable as error:
            self._known_seen = None
            if not self._setup_search_failed:
                logger.warning("The search with the setup Wi-Fi open failed: %s", error)
            self._setup_search_failed = True
            return
        self._setup_search_failed = False
        seen = {point.ssid for point in points}
        if any(network.ssid in seen for network in saved):
            self._known_seen = True
        elif not points or any(network.hidden for network in saved):
            # Nothing at all may be a search not made, and a hidden network never shows: nothing can be said.
            self._known_seen = None
        else:
            self._known_seen = False

    async def _wipe_all(self) -> None:
        reading = await self._observe()
        if not reading.setup_ready:
            return
        online = reading.ethernet and bool(self._cable_online)
        if not online:
            # Noted first: if what follows fails, the alternation opens the setup Wi-Fi.
            self._remember_opening()
        saved = [profile for network in await self._control.saved() for profile in network.profiles]
        await self._control.delete(saved + await self._control.unproven())
        if not online:
            await self._control.close_setup()
            await self._open()
