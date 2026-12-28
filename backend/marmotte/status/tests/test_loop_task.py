import asyncio
import contextlib
import logging
import socket
import tempfile
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest
from asgiref.sync import sync_to_async
from django.conf import settings
from django.utils import timezone
from pytest_django import Settings

from marmotte.climate.utils.simulated import SimulatedSensor
from marmotte.climate.utils.watcher import ClimateWatcher
from marmotte.common.enums import NetworkLink
from marmotte.common.enums import NotificationKind
from marmotte.common.round_status import ROUND_STATUS_FILE_NAME
from marmotte.common.service_notify import ServiceNotifier
from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.utils.camera_watch import CameraWatcher
from marmotte.live.utils.camera_watch import read_camera_on_demand
from marmotte.live.utils.go2rtc import StreamInfo
from marmotte.modes.tests.factories import set_mode_state
from marmotte.naming.tests.fakes import FakeDns
from marmotte.naming.utils.certificate import Certificate
from marmotte.naming.utils.certificate import CertificateWatcher
from marmotte.naming.utils.name_watch import NameWatcher
from marmotte.nest.utils.button_watch import ResetButtonWatcher
from marmotte.notifications.models import Claimant
from marmotte.notifications.models import Delivery
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.tests.fakes import FakePushSender
from marmotte.notifications.utils.push import PywebpushSender
from marmotte.notifications.utils.queue import enqueue
from marmotte.status.runtime import WebRuntime
from marmotte.status.runtime import make_network_watcher
from marmotte.status.schemas import StateOut
from marmotte.status.tests.fakes import FakeBootClock
from marmotte.status.tests.fakes import install_runtime
from marmotte.status.tests.fakes import make_live
from marmotte.status.tests.fakes import make_runtime
from marmotte.status.tests.fakes import write_live
from marmotte.status.utils.loop_task import LoopLock
from marmotte.status.utils.loop_task import run_web_loop
from marmotte.status.utils.loop_task import start_web_loop
from marmotte.status.utils.loop_task import stop_web_loop
from marmotte.status.utils.queue_rescue import QueueRescue
from marmotte.status.utils.web_loop import WebLoop

WAIT_TIMEOUT_S = 15.0
"""Longest wait for the loop to do something, in seconds: a failing test does not hang."""
EVERY_S = 0.01
"""Pause between two rounds in the tests: short, so that a test does not wait."""


class ClosingGo2rtc(FakeGo2rtc):
    """A fake go2rtc that notes what ran when it was closed, and the calls it got after."""

    def __init__(self) -> None:
        super().__init__()
        self.running_at_close: set[str] | None = None
        """The names of the tasks still running at the first call to ``aclose``; ``None`` before."""
        self.queries_after_close = 0
        """Calls to ``stream`` and ``preloaded`` made once closed."""

    async def stream(self) -> StreamInfo:
        if self.closed:
            self.queries_after_close += 1
        return await super().stream()

    async def preloaded(self) -> bool:
        if self.closed:
            self.queries_after_close += 1
        return await super().preloaded()

    async def aclose(self) -> None:
        if self.running_at_close is None:
            self.running_at_close = {task.get_name() for task in asyncio.all_tasks()}  # the tasks not over
        await super().aclose()


class FailingCloseCamera(CameraWatcher):
    """A camera watcher whose connection cannot be closed."""

    async def aclose(self) -> None:
        raise RuntimeError("the connection is stuck")


class ClosingCertificateWatcher(CertificateWatcher):
    """A certificate watcher that notes that it was closed."""

    def __init__(self) -> None:
        super().__init__(self._read_nothing, FakeBootClock())
        self.closed = False
        """Whether ``aclose`` was called."""

    async def _read_nothing(self) -> Certificate | None:
        return None

    async def aclose(self) -> None:
        self.closed = True


class CountingLoop(WebLoop):
    """A loop of the web that counts its rounds, and may fail the first ones."""

    def __init__(self, runtime: WebRuntime, failures: int = 0, *, always_fails: bool = False) -> None:
        super().__init__(runtime)
        self.rounds = 0
        """Rounds started, the failed ones included."""
        self._failures = failures
        self._always_fails = always_fails

    def run_once(self) -> StateOut:
        self.rounds += 1
        if self._always_fails or self.rounds <= self._failures:
            raise RuntimeError("database is locked")
        return super().run_once()


class FlakyLock(LoopLock):
    """A lock whose first attempt fails with an error of the file system, as a run folder that is not writable."""

    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self.attempts = 0

    def acquire(self) -> bool:
        self.attempts += 1
        if self.attempts == 1:
            raise PermissionError("the run folder is not writable")
        return super().acquire()


class RecordingNotifier(ServiceNotifier):
    """A notifier that notes each sign, with the rounds started when it was given."""

    def __init__(self, loop: CountingLoop) -> None:
        super().__init__()
        self._loop = loop
        self.signs: list[tuple[str, int]] = []

    def ready(self) -> None:
        self.signs.append(("ready", self._loop.rounds))

    def alive(self) -> None:
        self.signs.append(("alive", self._loop.rounds))


def _signs_of(loop: CountingLoop, lock: LoopLock, count: int = 3) -> list[tuple[str, int]]:
    """Run the loop until it gave ``count`` signs, stop it, and return them all."""
    notifier = RecordingNotifier(loop)
    stop = asyncio.Event()

    async def scenario() -> None:
        task = asyncio.create_task(
            run_web_loop(loop, lock, stop, every_s=EVERY_S, lock_retry_s=EVERY_S, notifier=notifier)
        )
        await _wait_until(lambda: len(notifier.signs) >= count)
        stop.set()
        await asyncio.wait_for(task, WAIT_TIMEOUT_S)

    asyncio.run(scenario())
    return notifier.signs


async def _wait_until(condition: Callable[[], bool]) -> bool:
    """Check ``condition`` until it holds, ``WAIT_TIMEOUT_S`` at most; return whether it held."""
    deadline = time.monotonic() + WAIT_TIMEOUT_S
    while not condition():
        if time.monotonic() > deadline:
            return False
        await asyncio.sleep(0.01)
    return True


class TestLoopLock:
    def test_second_lock_fails_while_held(self, tmp_path: Path) -> None:
        """While a lock holds the file, another one on the same file is refused, without waiting."""
        # GIVEN
        path = tmp_path / "run" / "web.lock"
        first = LoopLock(path)
        second = LoopLock(path)
        # WHEN
        taken_first = first.acquire()
        taken_second = second.acquire()
        # THEN
        assert taken_first is True
        assert taken_second is False
        first.release()

    def test_released_lock_can_be_taken(self, tmp_path: Path) -> None:
        """Once the first lock is released, another one takes the file."""
        # GIVEN
        path = tmp_path / "web.lock"
        first = LoopLock(path)
        second = LoopLock(path)
        first.acquire()
        # WHEN
        first.release()
        taken = second.acquire()
        # THEN
        assert taken is True
        second.release()

    def test_held_follows_the_lock(self, tmp_path: Path) -> None:
        """``held`` is true from the moment this lock holds the file to its release, and not while another one does."""
        # GIVEN
        path = tmp_path / "web.lock"
        first = LoopLock(path)
        second = LoopLock(path)
        # WHEN
        before = first.held
        first.acquire()
        second.acquire()
        while_held = (first.held, second.held)
        first.release()
        after = first.held
        # THEN
        assert before is False
        assert while_held == (True, False)
        assert after is False

    def test_lock_held_is_kept_by_a_second_call(self, tmp_path: Path) -> None:
        """A lock that already holds the file says so again, and a release of a lock that holds nothing is harmless."""
        # GIVEN
        lock = LoopLock(tmp_path / "web.lock")
        # WHEN
        lock.release()
        taken = lock.acquire()
        taken_again = lock.acquire()
        # THEN
        assert taken is True
        assert taken_again is True
        lock.release()
        lock.release()


@pytest.mark.django_db(transaction=True)
class TestRunWebLoop:
    def test_runs_until_stopped(self, tmp_path: Path) -> None:
        """The loop runs round after round, stops when asked, and gives the lock back."""
        # GIVEN
        loop = CountingLoop(make_runtime())
        lock = LoopLock(tmp_path / "run" / "web.lock")
        stop = asyncio.Event()

        async def scenario() -> tuple[bool, int, int]:
            task = asyncio.create_task(run_web_loop(loop, lock, stop, every_s=EVERY_S))
            running = await _wait_until(lambda: loop.rounds >= 3)
            stop.set()
            await asyncio.wait_for(task, WAIT_TIMEOUT_S)
            rounds_at_stop = loop.rounds
            await asyncio.sleep(10 * EVERY_S)
            return running, rounds_at_stop, loop.rounds

        # WHEN
        running, rounds_at_stop, rounds_later = asyncio.run(scenario())
        # THEN
        assert running is True
        assert rounds_later == rounds_at_stop
        other = LoopLock(tmp_path / "run" / "web.lock")
        assert other.acquire() is True
        other.release()

    def test_error_in_a_round_does_not_stop_the_loop(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        """A round that fails is logged and the next one runs."""
        # GIVEN
        runtime = make_runtime()
        loop = CountingLoop(runtime, failures=1)
        stop = asyncio.Event()

        async def scenario() -> bool:
            task = asyncio.create_task(run_web_loop(loop, LoopLock(tmp_path / "web.lock"), stop, every_s=EVERY_S))
            built = await _wait_until(lambda: runtime.latest_state is not None)
            stop.set()
            await asyncio.wait_for(task, WAIT_TIMEOUT_S)
            return built

        # WHEN
        with caplog.at_level(logging.ERROR):
            built = asyncio.run(scenario())
        # THEN
        assert built is True
        assert loop.rounds >= 2
        assert [record.message for record in caplog.records] == ["A round of the web loop failed"]

    def test_same_error_is_logged_once(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        """A round that fails every time is logged once, not at every round: the log does not fill up."""
        # GIVEN
        loop = CountingLoop(make_runtime(), always_fails=True)
        stop = asyncio.Event()

        async def scenario() -> None:
            task = asyncio.create_task(run_web_loop(loop, LoopLock(tmp_path / "web.lock"), stop, every_s=EVERY_S))
            await _wait_until(lambda: loop.rounds >= 5)
            stop.set()
            await asyncio.wait_for(task, WAIT_TIMEOUT_S)

        # WHEN
        with caplog.at_level(logging.ERROR):
            asyncio.run(scenario())
        # THEN
        assert loop.rounds >= 5
        assert len(caplog.records) == 1

    def test_waits_for_the_lock(self, tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
        """While another instance holds the lock the loop does not run, and it starts soon after the lock is free."""
        # GIVEN
        path = tmp_path / "web.lock"
        holder = LoopLock(path)
        assert holder.acquire() is True
        loop = CountingLoop(make_runtime())
        stop = asyncio.Event()
        lock_retry_s = 0.05

        async def scenario() -> tuple[int, bool]:
            task = asyncio.create_task(
                run_web_loop(loop, LoopLock(path), stop, every_s=EVERY_S, lock_retry_s=lock_retry_s)
            )
            # Several retries go by while the holder keeps the lock.
            await asyncio.sleep(5 * lock_retry_s)
            rounds_while_held = loop.rounds
            holder.release()
            started = await _wait_until(lambda: loop.rounds >= 1)
            stop.set()
            await asyncio.wait_for(task, WAIT_TIMEOUT_S)
            return rounds_while_held, started

        # WHEN
        with caplog.at_level(logging.WARNING):
            rounds_while_held, started = asyncio.run(scenario())
        # THEN
        assert rounds_while_held == 0
        assert started is True
        assert [record.levelno for record in caplog.records] == [logging.WARNING]
        assert "Another instance" in caplog.records[0].message

    def test_stop_is_seen_while_waiting_for_the_lock(self, tmp_path: Path) -> None:
        """A stop does not wait for the next try of the lock: the loop ends at once, not after a minute."""
        # GIVEN
        path = tmp_path / "web.lock"
        holder = LoopLock(path)
        assert holder.acquire() is True
        loop = CountingLoop(make_runtime())
        stop = asyncio.Event()

        async def scenario() -> float:
            task = asyncio.create_task(run_web_loop(loop, LoopLock(path), stop, lock_retry_s=60.0))
            # The loop has been refused the lock and now waits for its next try.
            await asyncio.sleep(0.1)
            asked_at = time.monotonic()
            stop.set()
            await asyncio.wait_for(task, WAIT_TIMEOUT_S)
            return time.monotonic() - asked_at

        # WHEN
        stopped_in_s = asyncio.run(scenario())
        # THEN
        assert stopped_in_s < 1.0
        assert loop.rounds == 0
        holder.release()

    def test_error_of_the_lock_is_logged_and_the_loop_runs_later(
        self, tmp_path: Path, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A lock that cannot be taken because of an error is logged as such, tried again, and then the loop runs."""
        # GIVEN
        loop = CountingLoop(make_runtime())
        lock = FlakyLock(tmp_path / "web.lock")
        stop = asyncio.Event()

        async def scenario() -> bool:
            task = asyncio.create_task(run_web_loop(loop, lock, stop, every_s=EVERY_S, lock_retry_s=0.05))
            started = await _wait_until(lambda: loop.rounds >= 1)
            stop.set()
            await asyncio.wait_for(task, WAIT_TIMEOUT_S)
            return started

        # WHEN
        with caplog.at_level(logging.ERROR):
            started = asyncio.run(scenario())
        # THEN
        assert started is True
        assert lock.attempts == 2
        assert [record.message for record in caplog.records] == ["The lock of the web loop could not be taken"]

    def test_ready_after_the_first_round(self, tmp_path: Path) -> None:
        """``ready`` is said once, when the first round is over."""
        # WHEN
        signs = _signs_of(CountingLoop(make_runtime()), LoopLock(tmp_path / "web.lock"))
        # THEN
        assert signs[:3] == [("ready", 1), ("alive", 1), ("alive", 2)]
        assert [name for name, _ in signs].count("ready") == 1

    def test_ready_after_a_first_round_that_fails(self, tmp_path: Path) -> None:
        """A database that refuses at start-up does not keep the web from being ready: systemd would kill it."""
        # WHEN
        signs = _signs_of(CountingLoop(make_runtime(), failures=1), LoopLock(tmp_path / "web.lock"))
        # THEN
        assert signs[0] == ("ready", 1)

    def test_alive_after_a_failed_round(self, tmp_path: Path) -> None:
        """Every round is a sign of life, a failed one too."""
        # WHEN
        signs = _signs_of(CountingLoop(make_runtime(), always_fails=True), LoopLock(tmp_path / "web.lock"), 4)
        # THEN
        assert signs[1:4] == [("alive", 1), ("alive", 2), ("alive", 3)]

    def test_alive_without_the_lock(self, tmp_path: Path) -> None:
        """A second web service, which runs no round, is ready and alive too."""
        # GIVEN
        path = tmp_path / "web.lock"
        holder = LoopLock(path)
        assert holder.acquire() is True
        # WHEN
        signs = _signs_of(CountingLoop(make_runtime()), LoopLock(path))
        holder.release()
        # THEN
        assert signs[:3] == [("ready", 0), ("alive", 0), ("alive", 0)]


@pytest.mark.django_db(transaction=True)
class TestStartAndStopWebLoop:
    def test_stop_without_start_does_nothing(self) -> None:
        """Stopping a loop that never started is harmless."""
        # WHEN / THEN
        asyncio.run(stop_web_loop())

    def test_start_runs_the_loop_and_stop_ends_it(self, settings: Settings) -> None:
        """The loop of the runtime runs in the background, holds the lock of the run folder, and stops on request."""
        # GIVEN
        runtime = install_runtime()
        lock_path = settings.RUN_DIR / "web.lock"

        async def scenario() -> tuple[bool, bool]:
            await start_web_loop()
            try:
                built = await _wait_until(lambda: runtime.latest_state is not None)
                probe = LoopLock(lock_path)
                taken_while_running = probe.acquire()
                probe.release()
            finally:
                await stop_web_loop()
            return built, taken_while_running

        # WHEN
        built, taken_while_running = asyncio.run(scenario())
        # THEN
        assert built is True
        assert taken_while_running is False
        after = LoopLock(lock_path)
        assert after.acquire() is True
        after.release()
        asyncio.run(stop_web_loop())

    def test_the_rescue_sends_while_the_service_is_down(
        self, settings: Settings, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Detection running and no file of the notifications service: a waiting delivery is taken by the web."""
        # GIVEN
        runtime = install_runtime(uptime_s=200.0)
        set_mode_state()
        make_phone("iPhone")
        (settings.RUN_DIR / ROUND_STATUS_FILE_NAME).unlink(missing_ok=True)
        write_live(settings.RUN_DIR, make_live(200.0))
        sender = FakePushSender()
        monkeypatch.setattr(PywebpushSender, "from_settings", lambda: sender)
        monkeypatch.setattr(QueueRescue, "every_s", EVERY_S)

        async def scenario() -> bool:
            await start_web_loop()
            try:
                # Queued once the loop has observed: before that the sending is unknown, not failed.
                await _wait_until(lambda: runtime.latest_state is not None)
                queued_at = timezone.now() - timedelta(seconds=10)
                await sync_to_async(enqueue)(NotificationKind.TEST, queued_at, now=queued_at)
                return await _wait_until(lambda: bool(sender.sent))
            finally:
                await stop_web_loop()

        # WHEN
        sent = asyncio.run(scenario())
        # THEN
        assert sent is True
        assert Delivery.objects.get().sent_by == Claimant.WEB

    def test_the_loop_of_the_server_speaks_to_systemd(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The loop started by the server sends its signs to the socket of ``NOTIFY_SOCKET``."""
        # GIVEN
        install_runtime()
        with (
            tempfile.TemporaryDirectory(dir="/tmp") as folder,
            socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as server,
        ):
            server.bind(f"{folder}/notify")
            server.settimeout(WAIT_TIMEOUT_S)
            monkeypatch.setenv("NOTIFY_SOCKET", f"{folder}/notify")

            async def scenario() -> bytes:
                await start_web_loop()
                try:
                    return await asyncio.to_thread(server.recv, 64)
                finally:
                    await stop_web_loop()

            # WHEN
            first = asyncio.run(scenario())
        # THEN
        assert first == b"READY=1"

    def test_start_and_stop_run_both_tasks_and_close_the_client(self) -> None:
        """With a watcher, the loop and the watcher run together; a stop ends both, then closes the client of go2rtc."""
        # GIVEN
        go2rtc = ClosingGo2rtc()
        runtime = install_runtime(go2rtc=go2rtc)
        runtime.camera_watcher = CameraWatcher(go2rtc, read_camera_on_demand)

        async def scenario() -> tuple[bool, set[str], set[str]]:
            await start_web_loop()
            try:
                asked = await _wait_until(lambda: go2rtc.queries > 0)
                running = {task.get_name() for task in asyncio.all_tasks()}
            finally:
                await stop_web_loop()
            return asked, running, {task.get_name() for task in asyncio.all_tasks()}

        # WHEN
        asked, running, remaining = asyncio.run(scenario())
        # THEN
        assert asked is True
        assert {"web-loop", "camera-watcher", "queue-rescue"} <= running
        assert remaining.isdisjoint({"web-loop", "camera-watcher"})
        assert go2rtc.closed is True
        assert go2rtc.running_at_close is not None
        assert go2rtc.running_at_close.isdisjoint({"web-loop", "camera-watcher"})
        assert go2rtc.queries_after_close == 0

    @pytest.mark.parametrize("second_service", [False, True])
    def test_the_reset_button_is_read_only_with_the_lock(self, settings: Settings, second_service: bool) -> None:
        """The button is watched as long as the loop runs here; a second web service never reads nor erases."""
        # GIVEN
        runtime = install_runtime()
        reads: list[None] = []

        async def reset() -> None:
            raise AssertionError("never pressed")

        runtime.reset_button = ResetButtonWatcher(lambda: reads.append(None) or False, reset)
        other = LoopLock(settings.RUN_DIR / "web.lock")
        if second_service:
            assert other.acquire()

        async def scenario() -> set[str]:
            await start_web_loop()
            try:
                if second_service:
                    await asyncio.sleep(10 * EVERY_S)
                else:
                    await _wait_until(lambda: bool(reads))
                return {task.get_name() for task in asyncio.all_tasks()}
            finally:
                await stop_web_loop()

        # WHEN
        try:
            running = asyncio.run(scenario())
        finally:
            other.release()
        # THEN
        assert "reset-button" in running
        assert bool(reads) is not second_service

    def test_every_watcher_is_closed_even_if_one_fails(self, caplog: pytest.LogCaptureFixture) -> None:
        """Each watcher runs as a task of its own; a stop closes them all, even when closing one fails."""
        # GIVEN
        go2rtc = ClosingGo2rtc()
        runtime = install_runtime(go2rtc=go2rtc)
        runtime.camera_watcher = FailingCloseCamera(go2rtc, read_camera_on_demand)
        certificate_watcher = ClosingCertificateWatcher()
        runtime.certificate_watcher = certificate_watcher

        async def scenario() -> set[str]:
            await start_web_loop()
            try:
                await _wait_until(lambda: go2rtc.queries > 0)
                return {task.get_name() for task in asyncio.all_tasks()}
            finally:
                await stop_web_loop()

        # WHEN
        with caplog.at_level(logging.ERROR):
            running = asyncio.run(scenario())
        # THEN
        assert {"web-loop", "camera-watcher", "certificate-watcher"} <= running
        assert certificate_watcher.closed is True
        assert [record.message for record in caplog.records] == ["The camera watcher could not be closed"]

    def test_network_watcher_runs(self) -> None:
        """The network watcher of the runtime runs as a task of its own."""
        # GIVEN
        runtime = install_runtime()
        runtime.network_watcher = make_network_watcher(True, settings.RUN_DIR, runtime.boot_clock)
        watcher = runtime.network_watcher

        async def scenario() -> tuple[bool, set[str]]:
            await start_web_loop()
            try:
                read = await _wait_until(lambda: watcher.status().link == NetworkLink.ETHERNET)
                return read, {task.get_name() for task in asyncio.all_tasks()}
            finally:
                await stop_web_loop()

        # WHEN
        read, running = asyncio.run(scenario())
        # THEN
        assert read
        assert "network-watcher" in running

    def test_climate_watcher_runs(self) -> None:
        """The climate watcher of the runtime measures as a task of its own."""
        # GIVEN
        runtime = install_runtime()
        watcher = ClimateWatcher(SimulatedSensor(settings.RUN_DIR), runtime.boot_clock)
        runtime.climate = watcher

        async def scenario() -> tuple[bool, set[str]]:
            await start_web_loop()
            try:
                read = await _wait_until(lambda: watcher.room() is not None)
                return read, {task.get_name() for task in asyncio.all_tasks()}
            finally:
                await stop_web_loop()

        # WHEN
        read, running = asyncio.run(scenario())
        # THEN
        assert read
        assert "climate-watcher" in running

    def test_name_watcher_runs_and_is_closed(self) -> None:
        """A name watcher runs as a task of its own, and is closed with the others when the web service stops."""
        # GIVEN
        runtime = install_runtime()
        dns = FakeDns()

        async def nothing() -> None:
            """What ``on_change`` and ``notify`` do here."""

        async def no_dns64() -> bool:
            """A network without a DNS64: the test never asks the resolver of the machine."""
            return False

        runtime.name_watcher = NameWatcher(
            dns,
            "sentinelle",
            host="sentinelle.marmotte.example",
            on_change=nothing,
            notify=nothing,
            ipv4=lambda: "192.168.1.10",
            ipv6=lambda: None,
            dns64=no_dns64,
        )

        async def scenario() -> set[str]:
            await start_web_loop()
            try:
                await _wait_until(lambda: len(dns.calls) > 0)
                return {task.get_name() for task in asyncio.all_tasks()}
            finally:
                await stop_web_loop()

        # WHEN
        running = asyncio.run(scenario())
        # THEN
        assert "name-watcher" in running
        assert dns.calls == [("records", "sentinelle"), ("create", "sentinelle", "A", "192.168.1.10"), ("aclose",)]

    def test_client_is_closed_when_the_stop_is_cancelled(self) -> None:
        """A stop cancelled while it waits for the tasks still closes the client of go2rtc."""
        # GIVEN
        go2rtc = ClosingGo2rtc()
        runtime = install_runtime(go2rtc=go2rtc)
        runtime.camera_watcher = CameraWatcher(go2rtc, read_camera_on_demand)

        async def scenario() -> None:
            await start_web_loop()
            await _wait_until(lambda: go2rtc.queries > 0)
            stopping = asyncio.create_task(stop_web_loop())
            await asyncio.sleep(0)  # the stop is under way: it waits for the tasks
            stopping.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await stopping

        # WHEN
        asyncio.run(scenario())
        # THEN
        assert go2rtc.closed is True

    def test_without_a_watcher_only_the_loop_runs(self) -> None:
        """A runtime with no camera watcher gets the loop of the web, and the cutter of the lives."""
        # GIVEN
        runtime = install_runtime()

        async def scenario() -> set[str]:
            await start_web_loop()
            try:
                await _wait_until(lambda: runtime.latest_state is not None)
                return {task.get_name() for task in asyncio.all_tasks()}
            finally:
                await stop_web_loop()

        # WHEN
        running = asyncio.run(scenario())
        # THEN
        assert "web-loop" in running
        assert "camera-watcher" not in running
        assert "live-cutter" in running
