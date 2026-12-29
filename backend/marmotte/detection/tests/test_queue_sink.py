import logging
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from collections.abc import Collection
from collections.abc import Iterator
from concurrent.futures import Executor
from datetime import UTC
from datetime import datetime
from datetime import timedelta
from uuid import UUID

import pytest
from django.db import OperationalError
from django.db import connection
from django.db import transaction
from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.common.enums import SoundClass
from marmotte.detection import queue_sink
from marmotte.detection.queue_sink import DRAIN_TIMEOUT_S
from marmotte.detection.queue_sink import ENQUEUE_RETRY_S
from marmotte.detection.queue_sink import THREAD_PREFIX
from marmotte.detection.queue_sink import QueueSink
from marmotte.detection.types import AlertEvent
from marmotte.notifications.models import Claimant
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import Notification
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.tests.fakes import FakePushSender
from marmotte.notifications.tests.fakes import status_result
from marmotte.notifications.utils.processing import FALLBACK_DELAY
from marmotte.notifications.utils.processing import Clock
from marmotte.notifications.utils.processing import claim_due
from marmotte.notifications.utils.processing import process_due
from marmotte.notifications.utils.push import PushSender
from marmotte.phones.models import Phone

START = datetime(2026, 11, 27, 14, 32, tzinfo=UTC)
"""Time of the alerts, on the clock of the detection."""
QUEUE_SINK_LOGGER = "marmotte.detection.queue_sink"
"""Logger of the module under test."""
WAIT_TIMEOUT_S = 15.0
"""Longest wait for something done by another thread, in seconds: a failing test does not hang."""
EMIT_BUDGET_S = 0.05
"""Time ``emit`` has to hand the alert over, in seconds: the loop of the micro cannot wait longer."""
ENDPOINT = "https://web.push.apple.com/iphone"
"""Endpoint of the subscription of the phone whose answers are dictated."""


def _event(number: int = 1, kind: SoundClass = SoundClass.CRY) -> AlertEvent:
    """Return an alert decided at ``START``, with an identifier made from ``number``."""
    return AlertEvent(UUID(int=number), kind, START, 21.0, False)


def _clock(now: list[datetime]) -> Clock:
    """Return a clock that tells ``now[0]``: the test moves the time by changing ``now[0]``."""
    return lambda: now[0]


def _clock_ahead() -> datetime:
    """Tell a time 5 s ahead of the wall clock: what was just queued is already due for the 2 s of the safety net."""
    return timezone.now() + timedelta(seconds=5)


def _due_at() -> datetime:
    """Return when the only delivery of the database is due: the time the queue wrote for it."""
    return Delivery.objects.get().next_attempt_at


def _wait_until(condition: Callable[[], bool]) -> bool:
    """Check ``condition`` until it holds, ``WAIT_TIMEOUT_S`` at most; return whether it held."""
    deadline = time.monotonic() + WAIT_TIMEOUT_S
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def _live_threads() -> list[str]:
    """Return the names of the threads of a ``QueueSink`` still alive."""
    return [thread.name for thread in threading.enumerate() if thread.name.startswith(THREAD_PREFIX)]


def _django_free(statement: str) -> subprocess.CompletedProcess[str]:
    """Run ``statement`` in a new Python, then check that Django was not imported."""
    code = f"{statement}\nimport sys\nassert 'django' not in sys.modules, 'django was imported'"
    env = {**os.environ, "MARMOTTE_ENV_FILE": ""}
    return subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=False, timeout=120
    )


class _ReleaseOnWarning(logging.Handler):
    """A log handler that sets ``release`` when its logger writes a warning: the test frees a blocked write then."""

    def __init__(self, release: threading.Event) -> None:
        super().__init__(level=logging.WARNING)
        self._release = release

    def emit(self, record: logging.LogRecord) -> None:
        """Set the event."""
        self._release.set()


class _Sinks:
    """Builds the sinks of a test, and closes them all at its end: no thread outlives the test."""

    def __init__(self) -> None:
        self._made: list[QueueSink] = []

    def make(
        self, sender: PushSender, clock: Clock = timezone.now, *, enqueue_retry_s: float = ENQUEUE_RETRY_S
    ) -> QueueSink:
        """Build a sink for ``sender``, to be closed with the test."""
        sink = QueueSink(sender, clock, enqueue_retry_s=enqueue_retry_s)
        self._made.append(sink)
        return sink

    def close_all(self) -> None:
        """Close every sink at once, without waiting for what it still has to send."""
        for sink in self._made:
            sink.close(timeout_s=0.0)


@pytest.fixture
def sinks() -> Iterator[_Sinks]:
    """Give the test a builder of sinks that closes them when the test ends, passed or failed."""
    builder = _Sinks()
    try:
        yield builder
    finally:
        builder.close_all()


# The safety net sends from a pool of threads, so every test writes to the database outside of a transaction.
@pytest.mark.django_db(transaction=True)
class TestQueueSink:
    def test_emit_never_blocks(self, sinks: _Sinks) -> None:
        """While another thread holds the write lock of the database, emit hands the alert over at once."""
        # GIVEN
        sink = sinks.make(FakePushSender())
        locked = threading.Event()
        release = threading.Event()

        def hold_the_write_lock() -> None:
            """Write inside a transaction that stays open: the write lock is held until ``release``."""
            try:
                with transaction.atomic():
                    Phone.objects.create(name="Holder")
                    locked.set()
                    release.wait(WAIT_TIMEOUT_S)
            finally:
                connection.close()

        holder = threading.Thread(target=hold_the_write_lock, name="holder")
        holder.start()
        try:
            assert locked.wait(WAIT_TIMEOUT_S)
            # WHEN
            started = time.perf_counter()
            sink.emit(_event())
            emitted_in_s = time.perf_counter() - started
        finally:
            release.set()
            holder.join(WAIT_TIMEOUT_S)
        sink.write_pending()
        # THEN
        assert emitted_in_s < EMIT_BUDGET_S
        assert Notification.objects.filter(pk=_event().id).exists()

    def test_writes_the_alert_with_its_id(self, sinks: _Sinks) -> None:
        """A pending alert is written as a cry notification that has the identifier of the alert."""
        # GIVEN
        make_phone()
        event = _event()
        sink = sinks.make(FakePushSender())
        sink.emit(event)
        # WHEN
        sink.write_pending()
        # THEN
        notification = Notification.objects.get()
        assert notification.pk == event.id
        assert notification.kind == NotificationKind.CRY
        assert notification.event_at == event.at
        assert Delivery.objects.get().status == DeliveryStatus.PENDING
        assert sink.tracked == frozenset({event.id})

    def test_writes_each_kind_of_alert_as_its_notification(self, sinks: _Sinks) -> None:
        """An alert of the scream net is a ``scream`` notification: the kind follows the sound class."""
        # GIVEN
        make_phone()
        sink = sinks.make(FakePushSender())
        sink.emit(_event(kind=SoundClass.SCREAM))
        # WHEN
        sink.write_pending()
        # THEN
        assert Notification.objects.get().kind == NotificationKind.SCREAM

    def test_sends_after_two_seconds_when_the_service_is_down(self, sinks: _Sinks) -> None:
        """Nobody took the delivery: nothing is sent at 1.9 s, then the safety net sends it at 2 s."""
        # GIVEN
        make_phone()
        sender = FakePushSender()
        now = [START]
        sink = sinks.make(sender, _clock(now))
        sink.emit(_event())
        sink.write_pending()
        due_at = _due_at()
        # WHEN
        now[0] = due_at + timedelta(seconds=1.9)
        sink.fallback_step()
        sent_before = len(sender.sent)
        now[0] = due_at + timedelta(seconds=2)
        sink.fallback_step()
        # THEN
        delivery = Delivery.objects.get()
        assert sent_before == 0
        assert len(sender.sent) == 1
        assert delivery.status == DeliveryStatus.SENT
        assert delivery.sent_by == Claimant.DETECTION

    def test_sends_after_the_clock_was_set_back(self, sinks: _Sinks) -> None:
        """The service is down and the clock goes back by one hour: the safety net sends 2 s after its next step."""
        # GIVEN
        make_phone()
        sender = FakePushSender()
        now = [START]
        sink = sinks.make(sender, _clock(now))
        sink.emit(_event())
        sink.write_pending()
        set_back = _due_at() - timedelta(hours=1)
        # WHEN
        for since_jump in (timedelta(0), FALLBACK_DELAY):
            now[0] = set_back + since_jump
            sink.fallback_step()
        # THEN
        assert len(sender.sent) == 1
        assert Delivery.objects.get().sent_by == Claimant.DETECTION

    def test_leaves_alone_what_the_service_sent(self, sinks: _Sinks) -> None:
        """A delivery the service has sent is not sent again, and its alert is no longer tracked."""
        # GIVEN
        make_phone()
        service_sender = FakePushSender()
        net_sender = FakePushSender()
        now = [START]
        sink = sinks.make(net_sender, _clock(now))
        sink.emit(_event())
        sink.write_pending()
        due_at = _due_at()
        process_due(service_sender, Claimant.SERVICE, _clock([due_at]))
        # WHEN
        now[0] = due_at + timedelta(seconds=30)
        sink.fallback_step()
        # THEN
        assert len(service_sender.sent) == 1
        assert net_sender.sent == []
        assert Delivery.objects.get().sent_by == Claimant.SERVICE
        assert sink.tracked == frozenset()

    def test_takes_over_a_frozen_service_after_ten_seconds(self, sinks: _Sinks) -> None:
        """A delivery the service claimed and never finished is taken over at 10 s, not at 9 s."""
        # GIVEN
        make_phone()
        sender = FakePushSender()
        now = [START]
        sink = sinks.make(sender, _clock(now))
        sink.emit(_event())
        sink.write_pending()
        claimed_at = _due_at()
        assert claim_due(Claimant.SERVICE, claimed_at)
        # WHEN
        now[0] = claimed_at + timedelta(seconds=9)
        sink.fallback_step()
        sent_before = len(sender.sent)
        now[0] = claimed_at + timedelta(seconds=10)
        sink.fallback_step()
        # THEN
        delivery = Delivery.objects.get()
        assert sent_before == 0
        assert len(sender.sent) == 1
        assert (delivery.status, delivery.sent_by) == (DeliveryStatus.SENT, Claimant.DETECTION)

    def test_keeps_tracking_an_alert_until_its_deliveries_end(self, sinks: _Sinks) -> None:
        """A send that must be retried leaves the alert tracked; the safety net waits its turn, then finishes it."""
        # GIVEN
        make_phone(endpoint=ENDPOINT)
        sender = FakePushSender()
        sender.respond(ENDPOINT, status_result(503))
        now = [START]
        sink = sinks.make(sender, _clock(now))
        sink.emit(_event())
        sink.write_pending()
        due_at = _due_at()
        # WHEN
        now[0] = due_at + timedelta(seconds=2)
        sink.fallback_step()
        tracked_after_failure = sink.tracked
        # The retry comes 1 s later, and the net takes it 2 s after it is due.
        now[0] = due_at + timedelta(seconds=4)
        sink.fallback_step()
        sent_before_its_turn = len(sender.sent)
        now[0] = due_at + timedelta(seconds=5)
        sink.fallback_step()
        # THEN
        assert tracked_after_failure == frozenset({_event().id})
        assert sent_before_its_turn == 1
        assert len(sender.sent) == 2
        assert Delivery.objects.get().status == DeliveryStatus.SENT
        assert sink.tracked == frozenset()

    def test_expires_what_is_overdue_when_the_service_is_down(self, sinks: _Sinks) -> None:
        """With the service absent and the push service down past the TTL, the retries end at the deadline: expired."""
        # GIVEN
        make_phone(endpoint=ENDPOINT)
        sender = FakePushSender()
        sender.respond(ENDPOINT, *[status_result(503)] * 100)
        now = [START]
        sink = sinks.make(sender, _clock(now))
        sink.emit(_event())
        sink.write_pending()
        deadline_at = Notification.objects.get().deadline_at
        last_attempt_at = START
        tracked_before_the_end = frozenset[UUID]()
        # WHEN
        for _ in range(100):
            # The net takes each retry 2 s after it is due, like the service would take it when due.
            now[0] = _due_at() + FALLBACK_DELAY
            sent_before = len(sender.sent)
            sink.fallback_step()
            if len(sender.sent) > sent_before:
                last_attempt_at = now[0]
            if Delivery.objects.get().status == DeliveryStatus.EXPIRED:
                break
            tracked_before_the_end = sink.tracked
        # THEN
        delivery = Delivery.objects.get()
        assert delivery.status == DeliveryStatus.EXPIRED
        assert delivery.attempts == len(sender.sent) >= 3
        # No send after the deadline, but for the 2 s of delay of the net on the last retry.
        assert last_attempt_at < deadline_at + FALLBACK_DELAY
        assert now[0] > deadline_at
        assert tracked_before_the_end == frozenset({_event().id})
        assert sink.tracked == frozenset()

    def test_stops_tracking_an_alert_without_any_recipient(self, sinks: _Sinks) -> None:
        """An alert queued for nobody has no delivery to wait for: it is not tracked after the first step."""
        # GIVEN
        sink = sinks.make(FakePushSender())
        sink.emit(_event())
        sink.write_pending()
        tracked_when_written = sink.tracked
        # WHEN
        sink.fallback_step()
        # THEN
        assert tracked_when_written == frozenset({_event().id})
        assert sink.tracked == frozenset()
        assert Notification.objects.count() == 1

    def test_writes_again_while_the_database_refuses(
        self, sinks: _Sinks, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A write that fails on the database is tried again until it works; the alert is then tracked and a warning."""
        # GIVEN
        make_phone()
        real_enqueue = queue_sink.enqueue
        attempts: list[UUID | None] = []

        def locked_twice(
            kind: NotificationKind, event_at: datetime, *, notification_id: UUID | None = None
        ) -> Notification:
            """Fail on the database twice, as a lock held too long would, then write."""
            attempts.append(notification_id)
            if len(attempts) <= 2:
                raise OperationalError("database is locked")
            return real_enqueue(kind, event_at, notification_id=notification_id)

        monkeypatch.setattr(queue_sink, "enqueue", locked_twice)
        sink = sinks.make(FakePushSender())
        sink.emit(_event())
        # WHEN
        with caplog.at_level(logging.WARNING, logger=QUEUE_SINK_LOGGER):
            sink.write_pending()
        # THEN
        warnings = [record for record in caplog.records if record.name == QUEUE_SINK_LOGGER]
        assert attempts == [_event().id] * 3
        assert Notification.objects.filter(pk=_event().id).exists()
        assert sink.tracked == frozenset({_event().id})
        assert [record.levelno for record in warnings] == [logging.WARNING]
        assert _event().id.hex in warnings[0].getMessage()
        assert "3 attempts" in warnings[0].getMessage()

    def test_gives_up_the_write_after_the_retry_window(
        self, sinks: _Sinks, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A write that still fails when the window ends is logged as critical, with the alert in hex."""
        # GIVEN
        attempts: list[UUID | None] = []

        def always_locked(
            kind: NotificationKind, event_at: datetime, *, notification_id: UUID | None = None
        ) -> Notification:
            """Fail on the database every time."""
            attempts.append(notification_id)
            raise OperationalError("disk I/O error")

        monkeypatch.setattr(queue_sink, "enqueue", always_locked)
        sink = sinks.make(FakePushSender(), enqueue_retry_s=0.3)
        sink.emit(_event())
        # WHEN
        started = time.monotonic()
        with caplog.at_level(logging.WARNING, logger=QUEUE_SINK_LOGGER):
            sink.write_pending()
        waited_s = time.monotonic() - started
        # THEN
        critical = [record for record in caplog.records if record.levelno == logging.CRITICAL]
        assert len(attempts) >= 2
        assert 0.3 <= waited_s < 3.0
        assert [record.name for record in critical] == [QUEUE_SINK_LOGGER]
        assert _event().id.hex in critical[0].getMessage()
        assert sink.tracked == frozenset()
        assert not Notification.objects.exists()

    def test_the_writer_thread_survives_an_error(
        self, sinks: _Sinks, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An alert that fails with an unexpected error is logged as critical; the next alert is still written."""
        # GIVEN
        make_phone()
        real_enqueue = queue_sink.enqueue

        def fails_for_the_first(
            kind: NotificationKind, event_at: datetime, *, notification_id: UUID | None = None
        ) -> Notification:
            """Fail on the first alert with an error that is not the database's, write the others."""
            if notification_id == _event(1).id:
                raise RuntimeError("unexpected")
            return real_enqueue(kind, event_at, notification_id=notification_id)

        monkeypatch.setattr(queue_sink, "enqueue", fails_for_the_first)
        sink = sinks.make(FakePushSender())
        # WHEN
        with caplog.at_level(logging.WARNING, logger=QUEUE_SINK_LOGGER):
            sink.start()
            sink.emit(_event(1))
            sink.emit(_event(2))
            second_written = _wait_until(lambda: Notification.objects.filter(pk=_event(2).id).exists())
        # THEN
        critical = [record for record in caplog.records if record.levelno == logging.CRITICAL]
        assert second_written
        assert not Notification.objects.filter(pk=_event(1).id).exists()
        assert len(critical) == 1
        assert _event(1).id.hex in critical[0].getMessage()
        assert critical[0].exc_info is not None

    @pytest.mark.parametrize(
        ("error", "level"),
        [
            (OperationalError("database is locked"), logging.WARNING),
            (RuntimeError("unexpected"), logging.ERROR),
        ],
    )
    def test_the_fallback_thread_survives_an_error(
        self,
        error: Exception,
        level: int,
        sinks: _Sinks,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """A failed step is logged, a database error without its traceback; the next step sends the alert."""
        # GIVEN
        make_phone()
        real_process_due = queue_sink.process_due
        calls: list[datetime] = []

        def fails_the_first_time(
            sender: PushSender,
            claimant: Claimant,
            clock: Clock,
            *,
            notification_ids: Collection[UUID] | None = None,
            min_due_age: timedelta = timedelta(0),
            pool: Executor | None = None,
        ) -> int:
            """Fail at the first step, then process as usual."""
            calls.append(clock())
            if len(calls) == 1:
                raise error
            return real_process_due(
                sender, claimant, clock, notification_ids=notification_ids, min_due_age=min_due_age, pool=pool
            )

        monkeypatch.setattr(queue_sink, "process_due", fails_the_first_time)
        monkeypatch.setattr(queue_sink, "FALLBACK_POLL_S", 0.01)
        sender = FakePushSender()
        sink = sinks.make(sender, _clock_ahead)
        # WHEN
        with caplog.at_level(logging.WARNING, logger=QUEUE_SINK_LOGGER):
            sink.start()
            sink.emit(_event())
            sent = _wait_until(lambda: sink.tracked == frozenset() and len(sender.sent) == 1)
        # THEN
        logged = [record for record in caplog.records if record.name == QUEUE_SINK_LOGGER]
        assert sent
        assert len(calls) >= 2
        assert [(record.levelno, record.exc_info is not None) for record in logged] == [(level, level == logging.ERROR)]
        assert str(error) in caplog.text

    def test_close_waits_for_the_fallback(self, sinks: _Sinks) -> None:
        """With the service absent, close returns once the safety net has sent the alert, after 2 s, in 15 s at most."""
        # GIVEN
        make_phone()
        sender = FakePushSender()
        sink = sinks.make(sender)
        sink.start()
        sink.emit(_event())
        # WHEN
        started = time.monotonic()
        sink.close()
        closed_after_s = time.monotonic() - started
        # THEN
        delivery = Delivery.objects.get()
        assert 1.0 <= closed_after_s < DRAIN_TIMEOUT_S
        assert len(sender.sent) == 1
        assert (delivery.status, delivery.sent_by) == (DeliveryStatus.SENT, Claimant.DETECTION)
        assert sink.tracked == frozenset()
        assert _live_threads() == []

    def test_close_gives_up_after_its_timeout(self, sinks: _Sinks, caplog: pytest.LogCaptureFixture) -> None:
        """An alert that is not sent in time is left to the service: close warns and returns, threads stopped."""
        # GIVEN
        make_phone()
        sender = FakePushSender()
        sink = sinks.make(sender)
        sink.start()
        sink.emit(_event())
        # Written and followed: the alert is then waiting for the 2 s of the net, whatever the speed of the writer.
        assert _wait_until(lambda: bool(sink.tracked))
        # WHEN
        started = time.monotonic()
        with caplog.at_level(logging.WARNING, logger=QUEUE_SINK_LOGGER):
            # Less than the 2 s the safety net waits before it takes a delivery.
            sink.close(timeout_s=0.5)
        closed_after_s = time.monotonic() - started
        # THEN
        assert closed_after_s < 5.0
        assert sender.sent == []
        assert Delivery.objects.get().status == DeliveryStatus.PENDING
        assert _event().id.hex in caplog.text
        assert _live_threads() == []

    def test_close_names_the_alerts_not_yet_written(
        self, sinks: _Sinks, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """When close gives up, it names the alert being written and the one waiting, not only the followed ones."""
        # GIVEN
        real_enqueue = queue_sink.enqueue
        entered = threading.Event()
        release = threading.Event()

        def blocked_until_released(
            kind: NotificationKind, event_at: datetime, *, notification_id: UUID | None = None
        ) -> Notification:
            """Hold the write of the first alert, as a database that does not answer would, then write."""
            entered.set()
            release.wait(WAIT_TIMEOUT_S)
            return real_enqueue(kind, event_at, notification_id=notification_id)

        monkeypatch.setattr(queue_sink, "enqueue", blocked_until_released)
        sink = sinks.make(FakePushSender())
        sink.start()
        sink.emit(_event(1))
        assert entered.wait(WAIT_TIMEOUT_S)
        sink.emit(_event(2))
        # The write is freed by the warning of the drain, which gave up: close can then join the writer.
        sink_logger = logging.getLogger(QUEUE_SINK_LOGGER)
        releasing = _ReleaseOnWarning(release)
        sink_logger.addHandler(releasing)
        # WHEN
        try:
            with caplog.at_level(logging.WARNING, logger=QUEUE_SINK_LOGGER):
                sink.close(timeout_s=0.3)
        finally:
            sink_logger.removeHandler(releasing)
            release.set()
        # THEN
        warning = next(
            record.getMessage()
            for record in caplog.records
            if record.levelno == logging.WARNING and record.name == QUEUE_SINK_LOGGER
        )
        assert _event(1).id.hex in warning
        assert _event(2).id.hex in warning
        assert _live_threads() == []

    def test_close_twice_is_harmless(self, sinks: _Sinks) -> None:
        """Closing again does nothing, whether the sink was started or not."""
        # GIVEN
        started = sinks.make(FakePushSender())
        started.start()
        never_started = sinks.make(FakePushSender())
        # WHEN
        started.close()
        started.close()
        never_started.close()
        never_started.close()
        # THEN
        assert _live_threads() == []

    def test_an_alert_after_close_is_dropped_without_an_error(
        self, sinks: _Sinks, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The loop of the micro never gets an error from emit: an alert emitted after close is only logged."""
        # GIVEN
        sink = sinks.make(FakePushSender())
        sink.start()
        sink.close()
        # WHEN
        with caplog.at_level(logging.ERROR, logger=QUEUE_SINK_LOGGER):
            sink.emit(_event())
        # THEN
        assert _event().id.hex in caplog.text
        assert not Notification.objects.exists()

    def test_cannot_start_twice(self, sinks: _Sinks) -> None:
        """A second start would leave the first threads running without anyone to stop them: it is refused."""
        # GIVEN
        sink = sinks.make(FakePushSender())
        sink.start()
        # WHEN / THEN
        with pytest.raises(RuntimeError, match="started"):
            sink.start()


class TestDjangoFreeImports:
    def test_the_bench_does_not_import_django(self) -> None:
        """The test bench stays free of Django: it runs on a machine that has no database."""
        # WHEN
        result = _django_free("import marmotte.detection.bench.runner")
        # THEN
        assert result.returncode == 0, result.stderr

    def test_the_command_line_does_not_import_django_by_itself(self) -> None:
        """Importing the command line does not import Django: only the queue sink brings it, when it is built."""
        # WHEN
        result = _django_free("import marmotte.detection.__main__")
        # THEN
        assert result.returncode == 0, result.stderr

    def test_the_check_does_catch_django(self) -> None:
        """The check itself fails when Django is imported (it is not blind)."""
        # WHEN
        result = _django_free("import django")
        # THEN
        assert result.returncode != 0
        assert "django was imported" in result.stderr
