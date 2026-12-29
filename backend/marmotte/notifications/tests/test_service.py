import logging
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import Executor
from concurrent.futures import Future
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from pathlib import Path
from typing import ClassVar

import pytest
from django.db import OperationalError
from django.db import connections
from django.utils import timezone
from pytest_django import Settings

from marmotte.base.tests.migration_leaf import unapply_leaf_migration
from marmotte.common.boot import make_boot_clock
from marmotte.common.enums import NotificationKind
from marmotte.common.round_status import is_round_recent
from marmotte.common.round_status import read_round_status
from marmotte.common.service_notify import ServiceNotifier
from marmotte.notifications import __main__ as notifications_main
from marmotte.notifications import service as service_module
from marmotte.notifications.models import Claimant
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import Notification
from marmotte.notifications.models import WriteCheck
from marmotte.notifications.service import PURGE_EVERY
from marmotte.notifications.service import RETENTION
from marmotte.notifications.service import SERVICE_WORKERS
from marmotte.notifications.service import NotificationService
from marmotte.notifications.service import purge_old
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.tests.fakes import FakePushSender
from marmotte.notifications.tests.fakes import sent_result
from marmotte.notifications.tests.fakes import status_result
from marmotte.notifications.utils.processing import Clock
from marmotte.notifications.utils.processing import expire_overdue
from marmotte.notifications.utils.push import PushMessage
from marmotte.notifications.utils.push import PushSender
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import PywebpushSender
from marmotte.notifications.utils.push import SendResult
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.vapid import VAPID_KEY_FILE

START = datetime(2026, 11, 27, 14, 32, tzinfo=UTC)
"""When each test begins, on its fake clock."""
IPHONE_ENDPOINT = "https://web.push.apple.com/iphone"
"""Endpoint of the iPhone's subscription, to hold its sends."""
PIXEL_ENDPOINT = "https://fcm.googleapis.com/fcm/send/pixel"
"""Endpoint of the Pixel's subscription."""
SERVICE_LOGGER = "marmotte.notifications.service"
"""Logger of the module under test."""
WAIT_TIMEOUT_S = 5.0
"""Longest wait for something done by another thread or process, in seconds: a failing test does not hang."""
MAX_ROUNDS = 20
"""Rounds after which a test that waits for the loop stops it, in case the alert is never sent."""


def _clock(now: list[datetime]) -> Clock:
    """Return a clock that tells ``now[0]``: the test moves the time by changing ``now[0]``."""
    return lambda: now[0]


def _wait_until(condition: Callable[[], bool]) -> bool:
    """Check ``condition`` until it holds, ``WAIT_TIMEOUT_S`` at most; return whether it held."""
    deadline = time.monotonic() + WAIT_TIMEOUT_S
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def _status_of(endpoint: str) -> str:
    """Return the status of the only delivery to the subscription ``endpoint``."""
    return Delivery.objects.get(subscription__endpoint=endpoint).status


def _closing_connections(work: Callable[[], None]) -> Callable[[], None]:
    """Return ``work`` made to close the database connection of its thread once done (Django opens one per thread)."""

    def run() -> None:
        try:
            work()
        finally:
            connections.close_all()

    return run


def _read_until(process: subprocess.Popen[str], text: str) -> str:
    """Return the error output of ``process`` up to its first line holding ``text``, or up to its end.

    A process still silent after ``WAIT_TIMEOUT_S`` (twice, for Django to start) is killed: the test fails, not hangs.
    """
    assert process.stderr is not None
    watchdog = threading.Timer(2 * WAIT_TIMEOUT_S, process.kill)
    watchdog.start()
    lines: list[str] = []
    try:
        for line in process.stderr:
            lines.append(line)
            if text in line:
                break
    finally:
        watchdog.cancel()
        watchdog.join()
    return "".join(lines)


class _ConnectionClosingPool(ThreadPoolExecutor):
    """A pool whose tasks close the database connection of their thread when done (Django opens one per thread)."""

    def submit[**P, T](self, fn: Callable[P, T], /, *args: P.args, **kwargs: P.kwargs) -> Future[T]:
        """Submit ``fn``, made to close the connection of its thread once it has run."""

        def closing(*args: P.args, **kwargs: P.kwargs) -> T:
            try:
                return fn(*args, **kwargs)
            finally:
                connections.close_all()

        return super().submit(closing, *args, **kwargs)


class _StoppingSender:
    """A ``PushSender`` that answers 201, then sets ``stop``: the loop ends after its first send."""

    def __init__(self, stop: threading.Event) -> None:
        self.sent: list[PushTarget] = []
        self._stop = stop

    def send(self, target: PushTarget, message: PushMessage) -> SendResult:
        """Record the send, ask the loop to stop, and answer 201."""
        self.sent.append(target)
        self._stop.set()
        return sent_result()


class _FakeService:
    """Stands for ``NotificationService`` in ``main``: it keeps what it is built with, and returns at once."""

    built: ClassVar[list[_FakeService]] = []
    """Every instance built since the fixture reset it."""
    asked_to_stop: ClassVar[bool] = True
    """Whether ``run`` returns as if a signal had asked for the stop; if not, as a loop that died."""

    def __init__(
        self,
        sender: PushSender,
        clock: Clock = timezone.now,
        pool: Executor | None = None,
        **callbacks: Callable[[], None],
    ) -> None:
        self.sender = sender
        self.pool = pool
        self.callbacks = callbacks
        self.stops: list[threading.Event] = []
        self.built.append(self)

    def run(self, stop: threading.Event) -> None:
        """Record the stop event, and set it if the test asks for it, as the signal handler would."""
        self.stops.append(stop)
        if self.asked_to_stop:
            stop.set()


@pytest.mark.django_db
class TestPurgeOld:
    def test_deletes_notifications_older_than_the_retention_with_their_deliveries(self) -> None:
        """A notification queued more than 7 days ago goes with its deliveries; the count is that of notifications."""
        # GIVEN
        make_phone("iPhone")
        make_phone("Pixel")
        old = enqueue(NotificationKind.CRY, START - timedelta(days=8), now=START - timedelta(days=8))
        just_kept = enqueue(NotificationKind.CRY, START - RETENTION, now=START - RETENTION)
        # The old alert is over (sent to one phone, expired for the other): only a finished alert is purged.
        old_sent, old_expired = Delivery.objects.filter(notification=old).order_by("pk")
        Delivery.objects.filter(pk=old_sent.pk).update(status=DeliveryStatus.SENT)
        Delivery.objects.filter(pk=old_expired.pk).update(status=DeliveryStatus.EXPIRED)
        # WHEN
        purged = purge_old(START)
        # THEN
        assert purged == 1
        assert list(Notification.objects.values_list("pk", flat=True)) == [just_kept.pk]
        assert not Delivery.objects.filter(notification_id=old.pk).exists()
        assert Delivery.objects.filter(notification_id=just_kept.pk).count() == 2

    @pytest.mark.parametrize("status", [DeliveryStatus.PENDING, DeliveryStatus.SENDING])
    def test_keeps_a_notification_that_still_has_a_waiting_delivery(self, status: DeliveryStatus) -> None:
        """After a clock jump of more than 7 days, an alert still waiting for one phone is not purged."""
        # GIVEN
        make_phone("iPhone")
        make_phone("Pixel")
        waiting = enqueue(NotificationKind.CRY, START, now=START)
        first, second = Delivery.objects.filter(notification=waiting).order_by("pk")
        Delivery.objects.filter(pk=first.pk).update(status=DeliveryStatus.SENT)
        Delivery.objects.filter(pk=second.pk).update(status=status)
        # WHEN
        purged = purge_old(START + timedelta(days=9))
        # THEN
        assert purged == 0
        assert Notification.objects.filter(pk=waiting.pk).exists()
        assert Delivery.objects.filter(notification=waiting).count() == 2

    @pytest.mark.parametrize(
        "status", [DeliveryStatus.SENT, DeliveryStatus.GONE, DeliveryStatus.FAILED, DeliveryStatus.EXPIRED]
    )
    def test_purges_a_notification_whose_deliveries_are_all_over(self, status: DeliveryStatus) -> None:
        """A delivery in a final status does not hold its notification back."""
        # GIVEN
        make_phone("iPhone")
        over = enqueue(NotificationKind.CRY, START, now=START)
        Delivery.objects.filter(notification=over).update(status=status)
        # WHEN
        purged = purge_old(START + RETENTION + timedelta(seconds=1))
        # THEN
        assert purged == 1
        assert not Notification.objects.filter(pk=over.pk).exists()

    def test_purges_a_notification_without_any_delivery(self) -> None:
        """A notification queued for nobody (a trace) goes at the end of the retention."""
        # GIVEN
        trace = enqueue(NotificationKind.CRY, START, now=START)
        # WHEN
        purged = purge_old(START + RETENTION + timedelta(seconds=1))
        # THEN
        assert purged == 1
        assert not Notification.objects.filter(pk=trace.pk).exists()


@pytest.mark.django_db
class TestNotificationService:
    def test_run_once_sends_pending_alerts(self) -> None:
        """One round sends a due alert to each recipient, recorded as sent by the service."""
        # GIVEN
        make_phone("iPhone")
        make_phone("Pixel")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        service = NotificationService(sender, _clock([START]))
        # WHEN
        service.run_once()
        # THEN
        deliveries = Delivery.objects.filter(notification=alert).order_by("pk")
        assert len(sender.sent) == 2
        assert [(delivery.status, delivery.sent_by) for delivery in deliveries] == [
            (DeliveryStatus.SENT, Claimant.SERVICE),
            (DeliveryStatus.SENT, Claimant.SERVICE),
        ]

    def test_a_clock_jump_after_refused_tokens_delays_the_alert_instead_of_losing_it(self) -> None:
        """Refused 3 times by a late clock, then the clock jumps 13 h: the alert is tried again, not expired."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        alert = enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(403), status_result(403), status_result(403))
        now = [START]
        service = NotificationService(sender, _clock(now))
        # Three attempts, 1 s then 2 s apart: the Pi has just started, its clock is late, the push service refuses.
        for seconds in (0, 1, 3):
            now[0] = START + timedelta(seconds=seconds)
            service.run_once()
        refused = Delivery.objects.get()
        # WHEN
        now[0] = START + timedelta(hours=13)
        service.run_once()
        # THEN
        delivery = Delivery.objects.get()
        assert refused.status == DeliveryStatus.PENDING
        assert refused.attempts == 3
        assert refused.next_attempt_at < alert.deadline_at
        assert delivery.status == DeliveryStatus.SENT
        assert delivery.attempts == 4
        assert len(sender.sent) == 4

    def test_purges_after_seven_days_once_a_day(self) -> None:
        """The first round purges the notifications older than 7 days; the next purge waits a day, not an hour."""
        # GIVEN
        make_phone("iPhone")
        eight_days_ago = START - timedelta(days=8)
        six_days_ago = START - timedelta(days=6)
        old = enqueue(NotificationKind.TEST, eight_days_ago, now=eight_days_ago)
        recent = enqueue(NotificationKind.TEST, six_days_ago, now=six_days_ago)
        # Over for a long time: a delivery still waiting would keep its notification.
        Delivery.objects.filter(notification=old).update(status=DeliveryStatus.SENT)
        now = [START]
        service = NotificationService(FakePushSender(), _clock(now))
        # WHEN
        service.run_once()
        after_first_round = list(Notification.objects.values_list("pk", flat=True))
        # Older than 7 days an hour later: only a new purge would delete it.
        aged_at = START - RETENTION - timedelta(minutes=30)
        aged = enqueue(NotificationKind.TEST, aged_at, now=aged_at)
        Delivery.objects.filter(notification=aged).update(status=DeliveryStatus.SENT)
        now[0] = START + timedelta(hours=1)
        service.run_once()
        kept_an_hour_later = Notification.objects.filter(pk=aged.pk).exists()
        now[0] = START + PURGE_EVERY
        service.run_once()
        # THEN
        assert after_first_round == [recent.pk]
        assert not Delivery.objects.filter(notification_id=old.pk).exists()
        assert kept_an_hour_later
        assert not Notification.objects.filter(pk=aged.pk).exists()

    @pytest.mark.parametrize(
        ("error", "level"),
        [
            (OperationalError("database is locked"), logging.WARNING),
            (RuntimeError("unexpected"), logging.ERROR),
        ],
    )
    def test_a_failing_purge_does_not_stop_the_sends(
        self,
        error: Exception,
        level: int,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A purge that raises is logged, a database error without its traceback, and the round still sends."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)

        def purge_fails(now: datetime) -> int:
            """Fail as the purge would on a locked or broken database."""
            raise error

        monkeypatch.setattr(service_module, "purge_old", purge_fails)
        sender = FakePushSender()
        # WHEN
        with caplog.at_level(logging.WARNING, logger=SERVICE_LOGGER):
            NotificationService(sender, _clock([START])).run_once()
        # THEN
        logged = [record for record in caplog.records if record.name == SERVICE_LOGGER]
        assert len(sender.sent) == 1
        assert Delivery.objects.get().status == DeliveryStatus.SENT
        assert [(record.levelno, record.exc_info is not None) for record in logged] == [(level, level == logging.ERROR)]
        assert str(error) in caplog.text

    def test_does_not_purge_nor_claim_once_asked_to_stop(self) -> None:
        """A round that starts after the stop was asked leaves the old notifications and the due alerts alone."""
        # GIVEN
        make_phone("iPhone")
        old = enqueue(NotificationKind.TEST, START - timedelta(days=8), now=START - timedelta(days=8))
        alert = enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        stop = threading.Event()
        stop.set()
        # WHEN
        NotificationService(sender, _clock([START])).run_once(stop)
        # THEN
        assert sender.sent == []
        assert Notification.objects.filter(pk=old.pk).exists()
        assert Delivery.objects.get(notification=alert).status == DeliveryStatus.PENDING

    @pytest.mark.parametrize(
        ("error", "level"),
        [
            (OperationalError("database is locked"), logging.WARNING),
            (RuntimeError("unexpected"), logging.ERROR),
        ],
    )
    def test_a_failed_round_does_not_stop_the_loop(
        self,
        error: Exception,
        level: int,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A round that fails is logged, a database error without its traceback, and the next round sends the alert."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        stop = threading.Event()
        rounds: list[datetime] = []

        def fails_the_first_time(now: datetime) -> int:
            """Fail at the first round, then expire as usual; stop the loop if the alert is still not sent."""
            rounds.append(now)
            if len(rounds) == 1:
                raise error
            if len(rounds) > MAX_ROUNDS:
                stop.set()
            return expire_overdue(now)

        monkeypatch.setattr(service_module, "expire_overdue", fails_the_first_time)
        sender = _StoppingSender(stop)
        service = NotificationService(sender, _clock([START]))
        # WHEN
        with caplog.at_level(logging.WARNING, logger=SERVICE_LOGGER):
            service.run(stop)
        # THEN
        logged = [record for record in caplog.records if record.name == SERVICE_LOGGER]
        assert len(rounds) == 2
        assert len(sender.sent) == 1
        assert Delivery.objects.get().status == DeliveryStatus.SENT
        assert [(record.levelno, record.exc_info is not None) for record in logged] == [(level, level == logging.ERROR)]
        assert str(error) in caplog.text

    @pytest.mark.django_db(transaction=True)
    def test_slow_phone_does_not_delay_the_other(self) -> None:
        """While the iPhone's push service holds its send, the Pixel's alert is sent and recorded."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        make_phone("Pixel", endpoint=PIXEL_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        release = sender.block(IPHONE_ENDPOINT)
        pool = _ConnectionClosingPool(SERVICE_WORKERS, thread_name_prefix="push")
        service = NotificationService(sender, _clock([START]), pool)
        round_thread = threading.Thread(target=_closing_connections(service.run_once))
        # WHEN
        try:
            round_thread.start()
            pixel_sent = _wait_until(lambda: _status_of(PIXEL_ENDPOINT) == DeliveryStatus.SENT)
            iphone_while_held = _status_of(IPHONE_ENDPOINT)
        finally:
            release.set()
            round_thread.join(WAIT_TIMEOUT_S)
            pool.shutdown(wait=True)
        # THEN
        assert pixel_sent
        assert iphone_while_held == DeliveryStatus.SENDING
        assert not round_thread.is_alive()
        assert _status_of(IPHONE_ENDPOINT) == DeliveryStatus.SENT

    @pytest.mark.django_db(transaction=True)
    def test_stops_when_asked(self) -> None:
        """Once asked to stop, the loop ends within a second, and its pool takes no more work."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        pool = _ConnectionClosingPool(SERVICE_WORKERS, thread_name_prefix="push")
        service = NotificationService(FakePushSender(), _clock([START]), pool)
        stop = threading.Event()
        loop = threading.Thread(target=_closing_connections(lambda: service.run(stop)))
        try:
            loop.start()
            # The loop is running: it has sent the alert.
            sent = _wait_until(lambda: Delivery.objects.get().status == DeliveryStatus.SENT)
            # WHEN
            asked_at = time.monotonic()
            stop.set()
            loop.join(WAIT_TIMEOUT_S)
            stopped_after_s = time.monotonic() - asked_at
        finally:
            stop.set()
            loop.join(WAIT_TIMEOUT_S)
        # THEN
        assert sent
        assert not loop.is_alive()
        assert stopped_after_s < 1.0
        with pytest.raises(RuntimeError, match="shutdown"):
            pool.submit(time.monotonic)

    @pytest.mark.django_db(transaction=True)
    def test_finishes_the_sends_in_progress_when_asked_to_stop(self) -> None:
        """A stop asked during a send waits for it: the delivery ends sent, not left claimed."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        release = sender.block(IPHONE_ENDPOINT)
        pool = _ConnectionClosingPool(SERVICE_WORKERS, thread_name_prefix="push")
        service = NotificationService(sender, _clock([START]), pool)
        stop = threading.Event()
        loop = threading.Thread(target=_closing_connections(lambda: service.run(stop)))
        try:
            loop.start()
            sending = _wait_until(lambda: bool(sender.sent))
            # WHEN
            stop.set()
            # Long enough for a loop that would not wait to end.
            loop.join(0.3)
            waited_for_the_send = loop.is_alive()
        finally:
            release.set()
            loop.join(WAIT_TIMEOUT_S)
        # THEN
        assert sending
        assert waited_for_the_send
        assert not loop.is_alive()
        assert Delivery.objects.get().status == DeliveryStatus.SENT


def _recording_service(calls: list[str], now: list[float], sender: PushSender | None = None) -> NotificationService:
    """A service that writes its callbacks into ``calls``, and whose monotonic clock is ``now[0]``."""
    return NotificationService(
        sender or FakePushSender(),
        _clock([START]),
        on_alive=lambda: calls.append("alive"),
        on_success=lambda: calls.append("success"),
        on_ready=lambda: calls.append("ready"),
        monotonic=lambda: now[0],
    )


@pytest.mark.django_db
class TestRoundSigns:
    def test_idle_round_on_a_read_only_base_is_not_a_success(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An empty queue writes nothing: the write check tells that the base refuses, logged once a minute."""

        # GIVEN
        def refuse(now: datetime) -> None:
            """Fail as a write on a read-only card."""
            raise OperationalError("attempt to write a readonly database")

        monkeypatch.setattr(WriteCheck, "touch", refuse)
        calls: list[str] = []
        now = [0.0]
        service = _recording_service(calls, now)
        # WHEN
        with caplog.at_level(logging.WARNING, logger=SERVICE_LOGGER):
            for second in range(3):
                now[0] = float(second)
                service.run_once()
        # THEN
        assert calls == ["alive"] * 3
        assert len([record for record in caplog.records if record.name == SERVICE_LOGGER]) == 1

    def test_the_base_is_written_once_a_minute(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The first round writes, then one every 60 s; a refused write is tried again at the next round."""
        # GIVEN
        written_at_s: list[float] = []
        now = [0.0]

        def touch(at: datetime) -> None:
            """Record the try, and refuse the one of second 60."""
            written_at_s.append(now[0])
            if now[0] == 60.0:
                raise OperationalError("database is locked")

        monkeypatch.setattr(WriteCheck, "touch", touch)
        calls: list[str] = []
        service = _recording_service(calls, now)
        # WHEN
        for second in (0.0, 59.0, 60.0, 61.0, 62.0):
            now[0] = second
            service.run_once()
        # THEN
        assert written_at_s == [0.0, 60.0, 61.0]
        assert calls.count("success") == 4

    def test_alerts_leave_before_the_write_check(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A write that waits or fails never delays an alert."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sent_before: list[int] = []
        monkeypatch.setattr(WriteCheck, "touch", lambda at: sent_before.append(len(sender.sent)))
        # WHEN
        _recording_service([], [0.0], sender).run_once()
        # THEN
        assert sent_before == [1]

    def test_waiting_for_the_sends_counts_as_alive_and_successful(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """What the round calls while it waits gives both signs."""
        # GIVEN
        calls: list[str] = []

        def waits_once(*args: object, on_wait: Callable[[], None], **kwargs: object) -> int:
            """Stand for ``process_due`` waiting for a slow send."""
            on_wait()
            calls.append("sent")
            return 1

        monkeypatch.setattr(service_module, "process_due", waits_once)
        # WHEN
        _recording_service(calls, [0.0]).run_once()
        # THEN
        assert calls == ["alive", "success", "sent", "success", "alive"]

    def test_ready_after_a_first_round_that_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The service is ready once its first round is over, successful or not, and says so only once."""
        # GIVEN
        stop = threading.Event()
        rounds: list[datetime] = []

        def fails(now: datetime) -> int:
            """Fail every round; stop the loop at the second."""
            rounds.append(now)
            if len(rounds) == 2:
                stop.set()
            raise OperationalError("database is locked")

        monkeypatch.setattr(service_module, "expire_overdue", fails)
        calls: list[str] = []
        # WHEN
        _recording_service(calls, [0.0]).run(stop)
        # THEN
        assert calls == ["alive", "ready", "alive"]


class TestCommandLine:
    @pytest.fixture
    def fake_service(self, monkeypatch: pytest.MonkeyPatch) -> type[_FakeService]:
        """Replace the service that ``main`` builds with a fake that returns at once, as if a signal had stopped it."""
        monkeypatch.setattr(service_module, "NotificationService", _FakeService)
        monkeypatch.setattr(_FakeService, "built", [])
        monkeypatch.setattr(_FakeService, "asked_to_stop", True)
        return _FakeService

    @pytest.mark.django_db
    def test_main_wires_the_real_sender(
        self, fake_service: type[_FakeService], settings: Settings, tmp_path: Path
    ) -> None:
        """The command line creates the VAPID key, runs the service with the real sender, then restores the signals."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        settings.SIMULATION = True
        handlers_before = [signal.getsignal(number) for number in notifications_main.STOP_SIGNALS]
        # WHEN
        status = notifications_main.main([])
        # THEN
        assert status == 0
        assert (tmp_path / VAPID_KEY_FILE).exists()
        assert len(fake_service.built) == 1
        assert isinstance(fake_service.built[0].sender, PywebpushSender)
        assert isinstance(fake_service.built[0].pool, ThreadPoolExecutor)
        assert [signal.getsignal(number) for number in notifications_main.STOP_SIGNALS] == handlers_before

    @pytest.mark.django_db
    def test_main_wires_the_signs_of_life_and_the_round_status(
        self,
        fake_service: type[_FakeService],
        monkeypatch: pytest.MonkeyPatch,
        settings: Settings,
        tmp_path: Path,
    ) -> None:
        """systemd hears the loop, and each successful round is written to the run folder for the web."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        settings.RUN_DIR = tmp_path / "run"
        settings.SIMULATION = True
        sent: list[str] = []
        monkeypatch.setattr(ServiceNotifier, "ready", lambda self: sent.append("ready"))
        monkeypatch.setattr(ServiceNotifier, "alive", lambda self: sent.append("alive"))
        notifications_main.main([])
        callbacks = fake_service.built[0].callbacks
        # WHEN
        callbacks["on_ready"]()
        callbacks["on_alive"]()
        callbacks["on_success"]()
        # THEN
        status = read_round_status(settings.RUN_DIR / "notifications.json")
        assert sent == ["ready", "alive"]
        assert is_round_recent(status, make_boot_clock(True, settings.RUN_DIR).read())

    @pytest.mark.django_db
    def test_a_status_that_cannot_be_written_is_only_logged(
        self,
        fake_service: type[_FakeService],
        caplog: pytest.LogCaptureFixture,
        settings: Settings,
        tmp_path: Path,
    ) -> None:
        """A full or missing run folder never interrupts a round in the middle of its sends; logged once."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        settings.RUN_DIR = tmp_path / "run"
        settings.SIMULATION = True
        notifications_main.main([])
        on_success = fake_service.built[0].callbacks["on_success"]
        # A folder where the file should be: the write fails.
        (settings.RUN_DIR / "notifications.json").mkdir(parents=True)
        # WHEN
        with caplog.at_level(logging.WARNING, logger="marmotte.notifications"):
            on_success()
            on_success()
        # THEN
        assert len([record for record in caplog.records if record.name == "marmotte.notifications"]) == 1

    @pytest.mark.django_db
    def test_main_fails_when_the_loop_ends_without_a_stop_asked(
        self,
        fake_service: type[_FakeService],
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
        settings: Settings,
        tmp_path: Path,
    ) -> None:
        """A loop that ends while nobody asked for the stop makes the command return 1, for systemd to restart it."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        settings.SIMULATION = True
        monkeypatch.setattr(fake_service, "asked_to_stop", False)
        # WHEN
        with caplog.at_level(logging.INFO, logger="marmotte.notifications"):
            status = notifications_main.main([])
        # THEN
        assert status == 1
        assert not fake_service.built[0].stops[0].is_set()
        assert [record.levelno for record in caplog.records if record.name == "marmotte.notifications"] == [
            logging.INFO,
            logging.ERROR,
        ]

    @pytest.mark.django_db
    def test_main_refuses_to_start_on_a_database_to_migrate(
        self,
        fake_service: type[_FakeService],
        caplog: pytest.LogCaptureFixture,
        settings: Settings,
        tmp_path: Path,
    ) -> None:
        """A database that lacks a migration stops the start-up with status 1 and an error naming the command."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        unapplied = unapply_leaf_migration("notifications")
        # WHEN
        with caplog.at_level(logging.INFO, logger="marmotte.notifications"):
            status = notifications_main.main([])
        # THEN
        [error] = [record for record in caplog.records if record.name == "marmotte.notifications"]
        assert status == 1
        assert fake_service.built == []
        assert error.levelno == logging.ERROR
        assert unapplied in error.getMessage()
        assert "manage.py migrate" in error.getMessage()

    def test_refuses_to_start_for_real_on_a_database_never_migrated(self, tmp_path: Path) -> None:
        """Started for real on an empty data folder, the service exits with status 1 and says to run ``migrate``."""
        # GIVEN
        env = {**os.environ, "MARMOTTE_ENV_FILE": "", "MARMOTTE_DATA_DIR": str(tmp_path)}
        command = [sys.executable, "-m", "marmotte.notifications"]
        # WHEN
        result = subprocess.run(command, env=env, capture_output=True, text=True, check=False, timeout=120)
        # THEN
        assert result.returncode == 1, result.stderr
        assert "Notifications service not started" in result.stderr
        assert "manage.py migrate" in result.stderr

    def test_stops_cleanly_on_sigterm(self, tmp_path: Path) -> None:
        """Started for real on a migrated database, the service stops at SIGTERM (systemd) and returns 0."""
        # GIVEN
        env = {
            **os.environ,
            "MARMOTTE_ENV_FILE": "",
            "MARMOTTE_DATA_DIR": str(tmp_path),
            # The boot clock of a Mac, and never the real run folder of a Pi.
            "MARMOTTE_SIMULATION": "true",
            "MARMOTTE_RUN_DIR": str(tmp_path / "run"),
        }
        migrate = [sys.executable, "-m", "django", "migrate", "--verbosity=0"]
        subprocess.run(migrate, env=env, capture_output=True, check=True, timeout=120)
        command = [sys.executable, "-m", "marmotte.notifications"]
        with subprocess.Popen(command, env=env, stderr=subprocess.PIPE, text=True) as service:
            try:
                started = _read_until(service, "started")
                # WHEN
                service.send_signal(signal.SIGTERM)
                # Reads the rest of the log while it waits: a child that fills an unread pipe would block.
                _, rest = service.communicate(timeout=WAIT_TIMEOUT_S)
                status = service.returncode
            finally:
                if service.poll() is None:
                    service.kill()
        # THEN
        assert "started" in started, started
        assert status == 0, started + rest
        assert "stopped" in rest, rest
