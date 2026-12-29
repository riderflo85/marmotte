import json
import logging
import threading
import time
from collections.abc import Callable
from collections.abc import Iterator
from datetime import UTC
from datetime import datetime
from pathlib import Path
from uuid import UUID

import pytest
from django.db import InterfaceError
from django.db import OperationalError

from marmotte.common.enums import NotificationKind
from marmotte.common.enums import SoundClass
from marmotte.detection import last_resort as last_resort_module
from marmotte.detection import queue_sink
from marmotte.detection.last_resort import SNAPSHOT_EVERY_S
from marmotte.detection.last_resort import LastResort
from marmotte.detection.queue_sink import QueueSink
from marmotte.detection.types import AlertEvent
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.tests.fakes import FakePushSender
from marmotte.notifications.tests.fakes import status_result
from marmotte.notifications.utils.push import PushMessage
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import SendOutcome
from marmotte.notifications.utils.push import SendResult
from marmotte.notifications.utils.texts import ALERT_TTL_S

START = datetime(2026, 11, 27, 14, 32, tzinfo=UTC)
"""Time of the alerts, on the clock of the detection."""
APP_URL = "https://marmotte.example:8443"
"""Address of the app, as ``settings.APP_URL`` gives it (no final slash)."""
LAST_RESORT_LOGGER = "marmotte.detection.last_resort"
"""Logger of the module under test."""
QUEUE_SINK_LOGGER = "marmotte.detection.queue_sink"
"""Logger of the sink that hands the alerts over."""
WAIT_TIMEOUT_S = 15.0
"""Longest wait for something done by another thread, in seconds: a failing test does not hang."""
IPHONE = "https://web.push.apple.com/iphone"
"""Endpoint of the phone whose answers are dictated."""
ANDROID = "https://fcm.googleapis.com/fcm/send/android"
"""Endpoint of the second phone."""


def _event(number: int = 1, kind: SoundClass = SoundClass.CRY) -> AlertEvent:
    """Return an alert decided at ``START``, with an identifier made from ``number``."""
    return AlertEvent(UUID(int=number), kind, START, 21.0, False)


def _monotonic(now: list[float]) -> Callable[[], float]:
    """Return a monotonic clock that tells ``now[0]``: the test moves the time by changing ``now[0]``."""
    return lambda: now[0]


def _wall_clock() -> datetime:
    """Tell a time 0.2 s after the alerts: the wall clock only dates the log."""
    return START.replace(microsecond=200_000)


def _wait_until(condition: Callable[[], bool]) -> bool:
    """Check ``condition`` until it holds, ``WAIT_TIMEOUT_S`` at most; return whether it held."""
    deadline = time.monotonic() + WAIT_TIMEOUT_S
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.01)
    return True


def _database_refuses(
    kind: NotificationKind, event_at: datetime, *, notification_id: UUID | None = None
) -> Notification:
    """Stand for ``enqueue`` on a card that went read-only."""
    raise OperationalError("disk I/O error")


def _last_resort(sender: FakePushSender, now: list[float]) -> LastResort:
    """Build a last resort whose monotonic clock is ``now[0]``."""
    return LastResort(sender, APP_URL, _monotonic(now), _wall_clock)


class _RaisingOnce(FakePushSender):
    """A sender whose first send raises an error that has the endpoint in its text, then answers as told."""

    def send(self, target: PushTarget, message: PushMessage) -> SendResult:
        """Raise at the first send, give the dictated answer after."""
        if not self.sent:
            self.sent.append((target, message))
            raise RuntimeError(f"connection to {target.endpoint} lost")
        return super().send(target, message)


@pytest.fixture
def sinks() -> Iterator[list[QueueSink]]:
    """Give the test the list where it keeps the sinks it starts; every one is closed when the test ends."""
    made: list[QueueSink] = []
    try:
        yield made
    finally:
        for sink in made:
            sink.close(timeout_s=0.0)


@pytest.mark.django_db
class TestLastResort:
    def test_sends_from_the_snapshot_when_the_database_refuses(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The write is refused: the alert goes to both phones of the copy, with no row, and a critical line."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE)
        make_phone("Pixel", endpoint=ANDROID)
        sender = FakePushSender()
        last_resort = _last_resort(sender, [0.0])
        last_resort.refresh_if_due()
        monkeypatch.setattr(queue_sink, "enqueue", _database_refuses)
        sink = QueueSink(sender, enqueue_retry_s=0.0, last_resort=last_resort)
        sink.emit(_event())
        # WHEN
        with caplog.at_level(logging.INFO):
            sink.write_pending()
        # THEN
        assert [target.endpoint for target, _ in sender.sent] == [IPHONE, ANDROID]
        message = sender.sent[0][1]
        assert message.topic == _event().id.hex
        assert f'"navigate": "{APP_URL}/live"' in message.payload
        assert not Notification.objects.exists()
        assert not Delivery.objects.exists()
        critical = [record for record in caplog.records if record.levelno == logging.CRITICAL]
        assert [record.name for record in critical] == [QUEUE_SINK_LOGGER, LAST_RESORT_LOGGER]
        line = critical[1].getMessage()
        assert f"alert={_event().id.hex}" in line
        assert "kind=cry" in line
        assert "cause=OperationalError" in line
        assert "subscriptions=2" in line
        assert IPHONE not in caplog.text
        assert ANDROID not in caplog.text
        assert sink.tracked == frozenset()

    def test_last_resort_without_time(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """An alert sent from memory while the clock is not set holds no time."""
        # GIVEN: the folder of systemd-timesyncd, without the file of a synchronisation.
        monkeypatch.setattr("marmotte.common.clock_sync.TIMESYNC_DIR", tmp_path)
        make_phone("iPhone", endpoint=IPHONE)
        sender = FakePushSender()
        last_resort = _last_resort(sender, [0.0])
        last_resort.refresh_if_due()
        # WHEN
        last_resort.send(_event())
        # THEN
        [(_target, message)] = sender.sent
        body = json.loads(message.payload)["notification"]["body"]
        assert body == "L'heure du babyphone n'est pas encore réglée"

    def test_sends_nothing_and_says_so_without_a_copy(self, caplog: pytest.LogCaptureFixture) -> None:
        """Before the first copy there is nobody to send to: the critical line says 0 subscriptions."""
        # GIVEN
        make_phone()
        sender = FakePushSender()
        last_resort = _last_resort(sender, [0.0])
        # WHEN
        with caplog.at_level(logging.CRITICAL, logger=LAST_RESORT_LOGGER):
            last_resort.send(_event())
        # THEN
        assert sender.sent == []
        assert last_resort.pending == 0
        assert "subscriptions=0" in caplog.text

    def test_keeps_the_last_snapshot_when_reading_fails(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A copy that cannot be read again is not lost: the old one serves, and a warning says why."""
        # GIVEN
        make_phone(endpoint=IPHONE)
        sender = FakePushSender()
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()

        def unreadable() -> list[object]:
            """Stand for the read of the recipients on a card that no longer answers."""
            raise OperationalError("disk I/O error")

        monkeypatch.setattr(last_resort_module, "recipients", unreadable)
        now[0] = SNAPSHOT_EVERY_S
        # WHEN
        with caplog.at_level(logging.WARNING, logger=LAST_RESORT_LOGGER):
            last_resort.refresh_if_due()
        last_resort.send(_event())
        # THEN
        warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "disk I/O error" in warnings[0].getMessage()
        assert "1 subscription" in warnings[0].getMessage()
        assert [target.endpoint for target, _ in sender.sent] == [IPHONE]
        assert IPHONE not in caplog.text

    def test_refreshes_the_snapshot_only_when_due(self) -> None:
        """The first call copies at once, the next ones only every ``SNAPSHOT_EVERY_S``."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE)
        sender = FakePushSender()
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        make_phone("Pixel", endpoint=ANDROID)
        now[0] = SNAPSHOT_EVERY_S - 1
        last_resort.refresh_if_due()
        # WHEN
        last_resort.send(_event(1))
        sent_before_due = len(sender.sent)
        now[0] = SNAPSHOT_EVERY_S
        last_resort.refresh_if_due()
        last_resort.send(_event(2))
        # THEN
        assert sent_before_due == 1
        assert [target.endpoint for target, _ in sender.sent[sent_before_due:]] == [IPHONE, ANDROID]

    def test_retries_in_memory_until_sent(self) -> None:
        """A 503 then a 201: the second try waits the 1 s of the backoff, then sends, and nothing is left."""
        # GIVEN
        make_phone(endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, status_result(503))
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        last_resort.send(_event())
        pending_after_send = last_resort.pending
        # WHEN
        now[0] = 0.5
        last_resort.step()
        sent_before_due = len(sender.sent)
        now[0] = 1.0
        last_resort.step()
        # THEN
        assert pending_after_send == 1
        assert sent_before_due == 1
        assert len(sender.sent) == 2
        assert sender.sent[0] == sender.sent[1]
        assert last_resort.pending == 0

    def test_a_send_under_way_is_still_pending(self) -> None:
        """While ``step`` waits for the push service, the send is still counted: ``close`` must not take it for done."""
        # GIVEN
        make_phone(endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, status_result(503))
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        last_resort.send(_event())
        release = sender.block(IPHONE)
        now[0] = 1.0
        stepping = threading.Thread(target=last_resort.step, name="stepping")
        # WHEN
        stepping.start()
        try:
            reached_the_push_service = _wait_until(lambda: len(sender.sent) == 2)
            pending_during_the_send = last_resort.pending
            alerts_during_the_send = last_resort.pending_alerts
        finally:
            release.set()
            stepping.join(WAIT_TIMEOUT_S)
        # THEN
        assert reached_the_push_service
        assert pending_during_the_send == 1
        assert alerts_during_the_send == frozenset({_event().id})
        assert last_resort.pending == 0

    def test_waits_for_the_retry_after_of_the_push_service(self) -> None:
        """A ``Retry-After`` longer than the backoff holds the next try back."""
        # GIVEN
        make_phone(endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, status_result(503, retry_after_s=30))
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        last_resort.send(_event())
        # WHEN
        now[0] = 29.0
        last_resort.step()
        sent_before_due = len(sender.sent)
        now[0] = 30.0
        last_resort.step()
        # THEN
        assert sent_before_due == 1
        assert len(sender.sent) == 2
        assert last_resort.pending == 0

    def test_does_not_wait_past_the_ttl_for_a_retry_after(self) -> None:
        """A ``Retry-After`` of an hour does not hold the alert back past its TTL: it would be sent an hour late."""
        # GIVEN
        make_phone(endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, status_result(503, retry_after_s=3600))
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        last_resort.send(_event())
        # WHEN
        now[0] = ALERT_TTL_S
        last_resort.step()
        # THEN
        assert len(sender.sent) == 2
        assert last_resort.pending == 0

    def test_gives_up_after_the_ttl_and_three_attempts(self, caplog: pytest.LogCaptureFixture) -> None:
        """A push service that never takes the message: it is dropped after the TTL and at least 3 attempts."""
        # GIVEN
        make_phone(endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, *[status_result(503)] * 10)
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        last_resort.send(_event())
        now[0] = 1.0
        last_resort.step()
        # The TTL passes after 2 attempts only: a third one is still made.
        now[0] = ALERT_TTL_S + 100.0
        last_resort.step()
        sent_when_over = len(sender.sent)
        pending_when_over = last_resort.pending
        # WHEN
        now[0] = ALERT_TTL_S + 200.0
        with caplog.at_level(logging.WARNING, logger=LAST_RESORT_LOGGER):
            last_resort.step()
        # THEN
        assert sent_when_over == 3
        assert pending_when_over == 1
        assert len(sender.sent) == 3
        assert last_resort.pending == 0
        assert _event().id.hex in caplog.text

    def test_keeps_trying_before_the_ttl_however_many_attempts(self) -> None:
        """Three attempts are not enough to give up while the alert is still worth sending."""
        # GIVEN
        make_phone(endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, *[status_result(503)] * 10)
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        last_resort.send(_event())
        # WHEN
        # Backoffs of 1, 2, 4 and 8 s: the 5th attempt is at 15 s.
        for moment in (1.0, 3.0, 7.0, 15.0):
            now[0] = moment
            last_resort.step()
        # THEN
        assert len(sender.sent) == 5
        assert last_resort.pending == 1

    @pytest.mark.parametrize("code", [410, 404, 400])
    def test_a_refused_subscription_is_never_tried_again(self, code: int) -> None:
        """A dead subscription (404, 410) or a refused message (400) ends there; the database is left alone."""
        # GIVEN
        make_phone(endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, status_result(code))
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        # WHEN
        last_resort.send(_event())
        now[0] = 1000.0
        last_resort.step()
        # THEN
        assert len(sender.sent) == 1
        assert last_resort.pending == 0
        assert PushSubscription.objects.get().invalid_at is None

    @pytest.mark.parametrize("code", [410, 403])
    def test_follows_a_subscription_that_changed_since_the_copy(self, code: int) -> None:
        """The old address refuses the alert: it is sent to the one the device has now, without writing anything."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, status_result(code))
        last_resort = _last_resort(sender, [0.0])
        last_resort.refresh_if_due()
        PushSubscription.objects.update(endpoint=ANDROID)
        # WHEN
        last_resort.send(_event())
        last_resort.step()
        # THEN
        assert [target.endpoint for target, _ in sender.sent] == [IPHONE, ANDROID]
        assert last_resort.pending == 0
        assert not Delivery.objects.exists()

    @pytest.mark.parametrize("error", [InterfaceError, RuntimeError])
    def test_a_failed_read_of_the_address_stops_nothing(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, error: type[Exception]
    ) -> None:
        """Everybody is sent to before any address is read, and an error of that read is only logged."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE)
        make_phone("Pixel", endpoint=ANDROID)
        sender = FakePushSender()
        sender.respond(IPHONE, status_result(410))
        last_resort = _last_resort(sender, [0.0])
        last_resort.refresh_if_due()
        sent_at_read: list[int] = []

        def fails(**_filters: object) -> None:
            sent_at_read.append(len(sender.sent))
            raise error(f"cannot read {IPHONE}")

        monkeypatch.setattr(PushSubscription.objects, "filter", fails)
        # WHEN
        with caplog.at_level(logging.INFO):
            last_resort.send(_event())
        # THEN
        assert [target.endpoint for target, _ in sender.sent] == [IPHONE, ANDROID]
        assert sent_at_read == [2]
        assert last_resort.pending == 0
        assert error.__name__ in caplog.text
        assert IPHONE not in caplog.text

    def test_an_unexpected_error_counts_as_a_retry(self, caplog: pytest.LogCaptureFixture) -> None:
        """A sender that raises does not stop the others nor the alert: the send is tried again, and logged."""
        # GIVEN
        # A phone that is not a recipient comes first: the pk of the iPhone differs from its place in the copy.
        make_phone("Muted", receives_alerts=False)
        iphone = make_phone("iPhone", endpoint=IPHONE)
        pixel = make_phone("Pixel", endpoint=ANDROID)
        sender = _RaisingOnce()
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        # WHEN
        with caplog.at_level(logging.ERROR, logger=LAST_RESORT_LOGGER):
            last_resort.send(_event())
        pending_after_send = last_resort.pending
        now[0] = 1.0
        last_resort.step()
        # THEN
        assert [target.endpoint for target, _ in sender.sent] == [IPHONE, ANDROID, IPHONE]
        assert pending_after_send == 1
        assert last_resort.pending == 0
        errors = [record for record in caplog.records if record.levelno == logging.ERROR]
        assert len(errors) == 1
        # The traceback of the log holds the text of the error, so the endpoint of this test's error: not the line.
        assert IPHONE not in errors[0].getMessage()
        assert f"alert={_event().id.hex} kind=cry phone={iphone.pk} " in errors[0].getMessage()
        assert f"phone={pixel.pk}" not in errors[0].getMessage()

    def test_logs_each_attempt_in_key_value_form(self, caplog: pytest.LogCaptureFixture) -> None:
        """Each attempt is one line of ``key=value`` that names the alert and the phone, never its endpoint."""
        # GIVEN
        make_phone("Muted", receives_alerts=False)
        iphone = make_phone("iPhone", endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, status_result(503))
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        # WHEN
        with caplog.at_level(logging.INFO, logger=LAST_RESORT_LOGGER):
            last_resort.send(_event())
            now[0] = 1.0
            last_resort.step()
        # THEN
        description = f"alert={_event().id.hex} kind=cry phone={iphone.pk} urgency=high ttl=600"
        lines = [record.getMessage() for record in caplog.records if record.levelno < logging.CRITICAL]
        assert lines == [
            f"Last resort attempt {description} http_status=503 duration_ms=0 outcome=retry attempt=1",
            f"Last resort: not sent, tried again in 1 s: {description} HTTP 503",
            f"Last resort attempt {description} http_status=201 duration_ms=0 outcome=sent attempt=2",
        ]
        assert IPHONE not in caplog.text

    def test_names_a_local_refusal_apart_from_a_refusal_of_the_push_service(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A message refused before any request is not said to be refused by the push service."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE)
        make_phone("Pixel", endpoint=ANDROID)
        sender = FakePushSender()
        sender.respond(IPHONE, SendResult(SendOutcome.FAILED, None, None, 0.0, "unusable subscription keys"))
        sender.respond(ANDROID, status_result(400))
        last_resort = _last_resort(sender, [0.0])
        last_resort.refresh_if_due()
        # WHEN
        with caplog.at_level(logging.ERROR, logger=LAST_RESORT_LOGGER):
            last_resort.send(_event())
        # THEN
        errors = [record.getMessage() for record in caplog.records if record.levelno == logging.ERROR]
        assert len(errors) == 2
        assert errors[0].startswith("Last resort: message refused before any request, never sent again: ")
        assert errors[1].startswith("Last resort: message refused by the push service, never sent again: ")

    def test_back_to_the_queue_when_the_database_returns(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """After a refused write, the next alert is written to the queue again: the last resort is for one alert."""
        # GIVEN
        make_phone(endpoint=IPHONE)
        real_enqueue = queue_sink.enqueue
        calls: list[UUID | None] = []

        def refuses_the_first_write(
            kind: NotificationKind, event_at: datetime, *, notification_id: UUID | None = None
        ) -> Notification:
            """Refuse the first write only, as a card that comes back would."""
            calls.append(notification_id)
            if len(calls) == 1:
                raise OperationalError("disk I/O error")
            return real_enqueue(kind, event_at, notification_id=notification_id)

        monkeypatch.setattr(queue_sink, "enqueue", refuses_the_first_write)
        sender = FakePushSender()
        last_resort = _last_resort(sender, [0.0])
        last_resort.refresh_if_due()
        sink = QueueSink(sender, enqueue_retry_s=0.0, last_resort=last_resort)
        sink.emit(_event(1))
        sink.write_pending()
        sink.emit(_event(2))
        # WHEN
        sink.write_pending()
        # THEN
        assert [target.endpoint for target, _ in sender.sent] == [IPHONE]
        assert sender.sent[0][1].topic == _event(1).id.hex
        assert [notification.pk for notification in Notification.objects.all()] == [_event(2).id]
        assert Delivery.objects.get().notification_id == _event(2).id
        assert sink.tracked == frozenset({_event(2).id})

    def test_a_failure_of_the_last_resort_does_not_stop_the_writer(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """If the last resort itself fails, the error is logged and the next alert is still taken."""
        # GIVEN
        monkeypatch.setattr(queue_sink, "enqueue", _database_refuses)
        sender = FakePushSender()
        last_resort = _last_resort(sender, [0.0])

        def broken(event: AlertEvent, cause: BaseException | None = None) -> None:
            """Fail as a bug would."""
            raise RuntimeError("bug")

        monkeypatch.setattr(last_resort, "send", broken)
        sink = QueueSink(sender, enqueue_retry_s=0.0, last_resort=last_resort)
        sink.emit(_event(1))
        sink.emit(_event(2))
        # WHEN
        with caplog.at_level(logging.ERROR, logger=QUEUE_SINK_LOGGER):
            sink.write_pending()
        # THEN
        assert _event(1).id.hex in caplog.text
        assert _event(2).id.hex in caplog.text
        assert [record.name for record in caplog.records if record.levelno == logging.ERROR] == [QUEUE_SINK_LOGGER] * 2


# The threads read and write the database from their own connection: nothing may stay in a transaction.
@pytest.mark.django_db(transaction=True)
class TestLastResortInTheThreads:
    def test_the_fallback_thread_refreshes_and_retries_even_if_its_step_fails(
        self, sinks: list[QueueSink], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A failing database step does not take the last resort's turn: that is when it is needed."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, status_result(503))
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        monkeypatch.setattr(queue_sink, "enqueue", _database_refuses)
        monkeypatch.setattr(queue_sink, "FALLBACK_POLL_S", 0.01)
        sink = QueueSink(sender, enqueue_retry_s=0.0, last_resort=last_resort)
        sinks.append(sink)
        step_calls = [0]
        real_step = last_resort.step

        def counting_step() -> None:
            """Count the turns of the thread: one per call, made after the copy of the same turn."""
            step_calls[0] += 1
            real_step()

        monkeypatch.setattr(last_resort, "step", counting_step)

        def step_fails() -> None:
            """Stand for ``fallback_step`` on a database that refuses every query."""
            raise OperationalError("disk I/O error")

        monkeypatch.setattr(sink, "fallback_step", step_fails)
        sink.start()
        sink.emit(_event(1))
        assert _wait_until(lambda: len(sender.sent) == 1 and last_resort.pending == 1)
        # WHEN
        # A phone arrives and the minute of the copy is over: the thread copies again, then retries the first send.
        make_phone("Pixel", endpoint=ANDROID)
        now[0] = SNAPSHOT_EVERY_S
        retried = _wait_until(lambda: len(sender.sent) == 2 and last_resort.pending == 0)
        # The turn that retried may have begun before the minute was over, so without the copy: wait for the next one.
        turns_so_far = step_calls[0]
        copied = _wait_until(lambda: step_calls[0] > turns_so_far)
        sink.emit(_event(2))
        # THEN
        assert retried
        assert copied
        assert _wait_until(lambda: len(sender.sent) == 4)
        assert [target.endpoint for target, _ in sender.sent] == [IPHONE, IPHONE, IPHONE, ANDROID]

    def test_close_waits_for_the_alerts_sent_from_memory(
        self, sinks: list[QueueSink], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A send of the last resort still to retry holds ``close`` back until the retry has succeeded."""
        # GIVEN
        make_phone(endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, status_result(503))
        now = [0.0]
        last_resort = _last_resort(sender, now)
        last_resort.refresh_if_due()
        monkeypatch.setattr(queue_sink, "enqueue", _database_refuses)
        monkeypatch.setattr(queue_sink, "FALLBACK_POLL_S", 0.01)
        sink = QueueSink(sender, enqueue_retry_s=0.0, last_resort=last_resort)
        sinks.append(sink)
        sink.start()
        sink.emit(_event())
        assert _wait_until(lambda: len(sender.sent) == 1 and last_resort.pending == 1)
        # The 1 s of the backoff goes by while ``close`` waits: nothing else moves the clock of the test.
        backoff_over = threading.Timer(0.2, now.__setitem__, args=(0, 1.0))
        backoff_over.start()
        # WHEN
        try:
            sink.close(timeout_s=WAIT_TIMEOUT_S)
        finally:
            backoff_over.cancel()
            backoff_over.join(WAIT_TIMEOUT_S)
        # THEN
        assert len(sender.sent) == 2
        assert last_resort.pending == 0

    def test_close_names_the_alerts_it_could_not_deliver_from_memory(
        self, sinks: list[QueueSink], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """When the wait ends with a send still to retry, the warning names the alert: nothing will send it later."""
        # GIVEN
        make_phone(endpoint=IPHONE)
        sender = FakePushSender()
        sender.respond(IPHONE, status_result(503))
        last_resort = _last_resort(sender, [0.0])
        last_resort.refresh_if_due()
        monkeypatch.setattr(queue_sink, "enqueue", _database_refuses)
        sink = QueueSink(sender, enqueue_retry_s=0.0, last_resort=last_resort)
        sinks.append(sink)
        sink.start()
        sink.emit(_event())
        assert _wait_until(lambda: len(sender.sent) == 1 and last_resort.pending == 1)
        # WHEN
        with caplog.at_level(logging.WARNING, logger=QUEUE_SINK_LOGGER):
            sink.close(timeout_s=0.3)
        # THEN
        warnings = [
            record.getMessage()
            for record in caplog.records
            if record.levelno == logging.WARNING and record.name == QUEUE_SINK_LOGGER
        ]
        assert len(warnings) == 1
        assert f"Sent from memory, not delivered, lost with the process: {_event().id.hex}" in warnings[0]
        assert len(sender.sent) == 1
