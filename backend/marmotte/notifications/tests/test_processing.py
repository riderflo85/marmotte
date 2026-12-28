import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC
from datetime import datetime
from datetime import timedelta

import pytest
from django.conf import settings
from django.db import OperationalError
from django.db import connection
from django.db import connections
from django.test.utils import CaptureQueriesContext

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Claimant
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.tests.fakes import FakePushSender
from marmotte.notifications.tests.fakes import sent_result
from marmotte.notifications.tests.fakes import status_result
from marmotte.notifications.utils import processing
from marmotte.notifications.utils.payload import build_message
from marmotte.notifications.utils.payload import content_of
from marmotte.notifications.utils.processing import RESERVATION
from marmotte.notifications.utils.processing import Clock
from marmotte.notifications.utils.processing import claim_due
from marmotte.notifications.utils.processing import expire_overdue
from marmotte.notifications.utils.processing import process_due
from marmotte.notifications.utils.processing import retry_delay_s
from marmotte.notifications.utils.processing import send_claimed
from marmotte.notifications.utils.processing import wait_for_sends
from marmotte.notifications.utils.push import PushMessage
from marmotte.notifications.utils.push import PushSender
from marmotte.notifications.utils.push import PushTarget
from marmotte.notifications.utils.push import SendOutcome
from marmotte.notifications.utils.push import SendResult
from marmotte.notifications.utils.queue import enqueue
from marmotte.phones.models import Phone

START = datetime(2026, 11, 27, 14, 32, tzinfo=UTC)
"""When each test begins, on its fake clock."""
FALLBACK_DELAY = timedelta(seconds=2)
"""How long a delivery is due before the safety net of the detection takes it."""
IPHONE_ENDPOINT = "https://web.push.apple.com/iphone"
"""Endpoint of the iPhone's subscription, to dictate its answers."""
PIXEL_ENDPOINT = "https://fcm.googleapis.com/fcm/send/pixel"
"""Endpoint of the Pixel's subscription."""
PROCESSING_LOGGER = "marmotte.notifications.utils.processing"
"""Logger of the module under test."""


def _clock(now: list[datetime]) -> Clock:
    """Return a clock that tells ``now[0]``: the test moves the time by changing ``now[0]``."""
    return lambda: now[0]


def _phone_ids_of(notification: Notification) -> list[int]:
    """Return the identifiers of the phones a notification is queued for, in order."""
    deliveries = Delivery.objects.filter(notification=notification).order_by("subscription__phone_id")
    return list(deliveries.values_list("subscription__phone_id", flat=True))


class _HookedSender:
    """A ``PushSender`` that runs ``during_send(target)`` while the push service answers, then answers ``result``."""

    def __init__(self, during_send: Callable[[PushTarget], None], result: SendResult) -> None:
        self._during_send = during_send
        self._result = result

    def send(self, target: PushTarget, message: PushMessage) -> SendResult:
        """Run ``during_send``, then answer ``result``."""
        self._during_send(target)
        return self._result


class _BrokenSender:
    """A ``PushSender`` that raises an error it was not written to raise."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    def send(self, target: PushTarget, message: PushMessage) -> SendResult:
        """Raise the error."""
        raise self._error


class _RefusesWrites:
    """A database execute wrapper that refuses the first ``count`` writes of a result, as a locked database would."""

    def __init__(self, count: int) -> None:
        self.refused = 0
        self._count = count

    def __call__(
        self,
        execute: Callable[[str, object, bool, dict[str, object]], object],
        sql: str,
        params: object,
        many: bool,
        context: dict[str, object],
    ) -> object:
        """Refuse the write of a result while the count lasts, let every other statement through."""
        if sql.startswith("UPDATE") and '"last_http_status"' in sql and self.refused < self._count:
            self.refused += 1
            raise OperationalError("database is locked")
        return execute(sql, params, many, context)


class _FakeSends:
    """Sends that end at given times, waited on a clock that each wait moves by its whole timeout."""

    def __init__(self, ends_at_s: list[float]) -> None:
        self.now = 0.0
        self.ends: dict[Future[object], float] = {Future(): end for end in ends_at_s}

    def monotonic(self) -> float:
        """The time of the fake clock."""
        return self.now

    def wait(
        self, pending: set[Future[object]], timeout: float, return_when: str
    ) -> tuple[set[Future[object]], set[Future[object]]]:
        """Stand for ``concurrent.futures.wait``."""
        self.now += timeout
        done = {future for future in pending if self.ends[future] <= self.now}
        return done, pending - done


class TestWaitForSends:
    def test_waiting_for_sends_is_a_sign_of_life(self) -> None:
        """A send that ends every 50 s, 200 s in all: a sign at each second of the wait."""
        # GIVEN
        sends = _FakeSends([50.0, 100.0, 150.0, 200.0])
        signs: list[float] = []
        # WHEN
        wait_for_sends(list(sends.ends), lambda: signs.append(sends.now), monotonic=sends.monotonic, wait=sends.wait)
        # THEN
        assert signs == [float(second) for second in range(1, 200)]

    def test_a_send_that_never_ends_is_not(self) -> None:
        """Past 60 s without any send ending, the wait gives no more sign."""
        # GIVEN
        sends = _FakeSends([200.0])
        signs: list[float] = []
        # WHEN
        wait_for_sends(list(sends.ends), lambda: signs.append(sends.now), monotonic=sends.monotonic, wait=sends.wait)
        # THEN
        assert signs == [float(second) for second in range(1, 60)]


class TestRetryDelay:
    @pytest.mark.parametrize(
        ("attempts", "retry_after_s", "to_deadline_s", "delay_s"),
        [
            pytest.param(1, None, 600.0, 1.0, id="first-backoff"),
            pytest.param(3, None, 600.0, 4.0, id="third-backoff"),
            pytest.param(7, None, 600.0, 60.0, id="backoff-stops-at-60-s"),
            pytest.param(12, None, 600.0, 60.0, id="backoff-stays-at-60-s"),
            pytest.param(1, 30.0, 600.0, 30.0, id="retry-after-wins-when-longer"),
            pytest.param(4, 2.0, 600.0, 8.0, id="backoff-wins-when-longer"),
            pytest.param(1, 3600.0, 500.0, 500.0, id="stops-at-the-deadline"),
            pytest.param(1, 3600.0, 0.0, 1.0, id="never-below-the-backoff-at-the-deadline"),
            pytest.param(2, 3600.0, -7200.0, 2.0, id="never-below-the-backoff-past-the-deadline"),
            pytest.param(1, 0.0, 600.0, 1.0, id="zero-retry-after"),
        ],
    )
    def test_gives_the_wait_before_the_next_try(
        self, attempts: int, retry_after_s: float | None, to_deadline_s: float, delay_s: float
    ) -> None:
        """The backoff, or the Retry-After when longer, cut at the deadline but never under the backoff."""
        # WHEN
        result = retry_delay_s(attempts, retry_after_s, to_deadline_s)
        # THEN
        assert result == delay_s


@pytest.mark.django_db
class TestClaimDue:
    def test_only_one_claimant_wins(self) -> None:
        """A delivery reserved by the service is not reserved again by the safety net."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        delivery = Delivery.objects.get()
        # WHEN
        by_service = claim_due(Claimant.SERVICE, START)
        by_detection = claim_due(Claimant.DETECTION, START + FALLBACK_DELAY, min_due_age=FALLBACK_DELAY)
        # THEN
        delivery.refresh_from_db()
        assert by_service == [delivery.pk]
        assert by_detection == []
        assert delivery.status == DeliveryStatus.SENDING
        assert delivery.claimed_by == Claimant.SERVICE
        assert delivery.claimed_at == START

    def test_a_delivery_claimed_since_the_lookup_is_not_taken_twice(self) -> None:
        """A delivery the service claims between the lookup and the claim of the safety net stays the service's."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        delivery = Delivery.objects.get()
        later = START + FALLBACK_DELAY
        raced = False
        by_service: list[int] = []

        def service_claims_first(
            execute: Callable[[str, object, bool, dict[str, object]], object],
            sql: str,
            params: object,
            many: bool,
            context: dict[str, object],
        ) -> object:
            """Let the service claim just before the first claim of the safety net reaches the database."""
            nonlocal raced
            if sql.startswith("UPDATE") and not raced:
                raced = True
                by_service.extend(claim_due(Claimant.SERVICE, later))
            return execute(sql, params, many, context)

        # WHEN
        with connection.execute_wrapper(service_claims_first):
            by_detection = claim_due(Claimant.DETECTION, later, min_due_age=FALLBACK_DELAY)
        # THEN
        delivery.refresh_from_db()
        assert by_service == [delivery.pk]
        assert by_detection == []
        assert delivery.claimed_by == Claimant.SERVICE

    def test_min_due_age_leaves_fresh_deliveries(self) -> None:
        """The safety net leaves a delivery due for less than 2 s to the service, and takes it at 2 s."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        delivery = Delivery.objects.get()
        # WHEN
        fresh = claim_due(Claimant.DETECTION, START + timedelta(seconds=1.9), min_due_age=FALLBACK_DELAY)
        due = claim_due(Claimant.DETECTION, START + FALLBACK_DELAY, min_due_age=FALLBACK_DELAY)
        # THEN
        assert fresh == []
        assert due == [delivery.pk]

    @pytest.mark.parametrize(
        ("holder", "taker", "min_due_age"),
        [
            (Claimant.SERVICE, Claimant.DETECTION, FALLBACK_DELAY),
            (Claimant.DETECTION, Claimant.SERVICE, timedelta(0)),
            (Claimant.SERVICE, Claimant.SERVICE, timedelta(0)),
        ],
        ids=["detection-after-service", "service-after-detection", "service-after-itself"],
    )
    def test_takes_over_a_reservation_older_than_10_s(
        self, holder: Claimant, taker: Claimant, min_due_age: timedelta
    ) -> None:
        """A reservation is taken over once it is 10 s old, not before, whoever holds it."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        [delivery_id] = claim_due(holder, START)
        # WHEN
        early = claim_due(taker, START + timedelta(seconds=9.9), min_due_age=min_due_age)
        late = claim_due(taker, START + RESERVATION, min_due_age=min_due_age)
        # THEN
        delivery = Delivery.objects.get(pk=delivery_id)
        assert early == []
        assert late == [delivery_id]
        assert delivery.claimed_by == taker
        assert delivery.claimed_at == START + RESERVATION

    def test_claims_alerts_first(self) -> None:
        """An alert is claimed before an information message due earlier, so it is sent first."""
        # GIVEN
        make_phone("iPhone")
        information = enqueue(NotificationKind.TEST, START, now=START)
        alert = enqueue(NotificationKind.CRY, START, now=START + timedelta(seconds=1))
        # WHEN
        claimed = claim_due(Claimant.SERVICE, START + timedelta(seconds=2))
        # THEN
        assert claimed == [
            Delivery.objects.get(notification=alert).pk,
            Delivery.objects.get(notification=information).pk,
        ]

    def test_only_claims_the_given_notifications(self) -> None:
        """With notification identifiers, the deliveries of the other notifications are left alone."""
        # GIVEN
        make_phone("iPhone")
        followed = enqueue(NotificationKind.CRY, START, now=START)
        other = enqueue(NotificationKind.TEST, START, now=START)
        # WHEN
        claimed = claim_due(Claimant.DETECTION, START + FALLBACK_DELAY, notification_ids=[followed.pk])
        # THEN
        assert claimed == [Delivery.objects.get(notification=followed).pk]
        assert Delivery.objects.get(notification=other).status == DeliveryStatus.PENDING


@pytest.mark.django_db
class TestSendClaimed:
    def test_sent_records_who_and_when(self) -> None:
        """A message taken by the push service is recorded as sent, with when and by which program."""
        # GIVEN
        phone = make_phone("iPhone")
        notification = enqueue(NotificationKind.CRY, START, now=START)
        [delivery_id] = claim_due(Claimant.DETECTION, START + FALLBACK_DELAY, min_due_age=FALLBACK_DELAY)
        sender = FakePushSender()
        now = [START + timedelta(seconds=3)]
        # WHEN
        outcome = send_claimed(delivery_id, sender, Claimant.DETECTION, _clock(now))
        # THEN
        delivery = Delivery.objects.get(pk=delivery_id)
        assert outcome == SendOutcome.SENT
        assert delivery.status == DeliveryStatus.SENT
        assert delivery.sent_at == START + timedelta(seconds=3)
        assert delivery.sent_by == Claimant.DETECTION
        assert delivery.attempts == 1
        assert delivery.last_http_status == 201
        assert delivery.last_error == ""
        expected_message = build_message(notification.pk, content_of(notification), settings.APP_URL)
        assert sender.sent == [(PushTarget.of(PushSubscription.objects.get(phone=phone)), expected_message)]

    def test_retry_backs_off_then_honours_retry_after(self) -> None:
        """A busy push service gets the delivery back 1 s later, or after its Retry-After when it is longer."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(503), status_result(429, retry_after_s=30))
        now = [START]
        clock = _clock(now)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        # WHEN
        first = send_claimed(delivery_id, sender, Claimant.SERVICE, clock)
        after_first = Delivery.objects.get(pk=delivery_id)
        now[0] = after_first.next_attempt_at
        claim_due(Claimant.SERVICE, now[0])
        second = send_claimed(delivery_id, sender, Claimant.SERVICE, clock)
        after_second = Delivery.objects.get(pk=delivery_id)
        # THEN
        assert first == SendOutcome.RETRY
        assert after_first.status == DeliveryStatus.PENDING
        assert after_first.claimed_by == ""
        assert after_first.claimed_at is None
        assert after_first.next_attempt_at == START + timedelta(seconds=1)
        assert after_first.attempts == 1
        assert after_first.last_http_status == 503
        assert after_first.last_error == "HTTP 503"
        assert second == SendOutcome.RETRY
        assert after_second.next_attempt_at == START + timedelta(seconds=1 + 30)
        assert after_second.attempts == 2
        assert after_second.last_http_status == 429

    @pytest.mark.parametrize(("attempts_before", "backoff_s"), [(0, 1), (1, 2), (2, 4), (5, 32), (6, 60), (9, 60)])
    def test_backoff_doubles_up_to_60_s(self, attempts_before: int, backoff_s: int) -> None:
        """The wait after a failed attempt doubles from 1 s, and stays at 60 s from the 7th failure on."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        Delivery.objects.update(attempts=attempts_before)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(503))
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        # WHEN
        send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START]))
        # THEN
        assert Delivery.objects.get(pk=delivery_id).next_attempt_at == START + timedelta(seconds=backoff_s)

    def test_retry_after_stops_at_the_deadline(self) -> None:
        """A Retry-After that goes past the deadline of the notification brings the next try back to the deadline."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        alert = enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(429, retry_after_s=3600))
        now = alert.deadline_at - timedelta(seconds=500)
        [delivery_id] = claim_due(Claimant.SERVICE, now)
        # WHEN
        send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([now]))
        # THEN
        assert Delivery.objects.get(pk=delivery_id).next_attempt_at == alert.deadline_at

    def test_retry_after_a_past_deadline_waits_the_backoff(self) -> None:
        """With the deadline already past (clock jump), a long Retry-After still waits the backoff, never less."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        alert = enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(429, retry_after_s=3600))
        now = alert.deadline_at + timedelta(hours=2)
        [delivery_id] = claim_due(Claimant.SERVICE, now)
        # WHEN
        send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([now]))
        # THEN
        assert Delivery.objects.get(pk=delivery_id).next_attempt_at == now + timedelta(seconds=1)

    def test_403_is_retried(self, caplog: pytest.LogCaptureFixture) -> None:
        """A refused VAPID token (clock of the Pi still late) is tried again later, with an error in the log."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(403))
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        # WHEN
        with caplog.at_level(logging.INFO, logger=PROCESSING_LOGGER):
            outcome = send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START]))
        # THEN
        delivery = Delivery.objects.get(pk=delivery_id)
        errors = [record for record in caplog.records if record.levelno == logging.ERROR]
        assert outcome == SendOutcome.RETRY
        assert delivery.status == DeliveryStatus.PENDING
        assert delivery.next_attempt_at == START + timedelta(seconds=1)
        assert delivery.last_http_status == 403
        assert len(errors) == 1
        assert "403" in errors[0].getMessage()

    def test_gone_invalidates_and_warns_the_others(self) -> None:
        """A dead subscription is invalidated, and the other recipients are told this phone no longer gets alerts."""
        # GIVEN
        iphone = make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        pixel = make_phone("Pixel")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(410))
        claim_due(Claimant.SERVICE, START)
        delivery = Delivery.objects.get(notification=alert, subscription__phone=iphone)
        now = [START + timedelta(seconds=1)]
        # WHEN
        outcome = send_claimed(delivery.pk, sender, Claimant.SERVICE, _clock(now))
        # THEN
        delivery.refresh_from_db()
        subscription = PushSubscription.objects.get(phone=iphone)
        warning = Notification.objects.get(kind=NotificationKind.SUBSCRIPTION_INVALID)
        assert outcome == SendOutcome.GONE
        assert delivery.status == DeliveryStatus.GONE
        assert delivery.attempts == 1
        assert delivery.last_http_status == 410
        assert subscription.invalid_at == START + timedelta(seconds=1)
        assert subscription.invalid_reason == "HTTP 410"
        assert warning.title == "iPhone ne reçoit plus les alertes"
        assert _phone_ids_of(warning) == [pixel.pk]

    def test_gone_without_any_other_recipient_warns_in_the_log(self, caplog: pytest.LogCaptureFixture) -> None:
        """When the dead subscription was the last one, the log says that no phone receives the alerts any more."""
        # GIVEN
        iphone = make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(410))
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        # WHEN
        with caplog.at_level(logging.WARNING, logger=PROCESSING_LOGGER):
            send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START]))
        # THEN
        warnings = [
            record
            for record in caplog.records
            if record.name == PROCESSING_LOGGER and record.levelno == logging.WARNING
        ]
        assert len(warnings) == 1
        assert f"phone={iphone.pk}" in warnings[0].getMessage()
        assert IPHONE_ENDPOINT not in caplog.text

    def test_gone_twice_warns_the_others_once(self) -> None:
        """A second answer 410 for an already invalid subscription queues no second warning."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        make_phone("Pixel")
        enqueue(NotificationKind.CRY, START, now=START)
        enqueue(NotificationKind.WHIMPER, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(410), status_result(404))
        # WHEN
        process_due(sender, Claimant.SERVICE, _clock([START]))
        # THEN
        subscription = PushSubscription.objects.get(endpoint=IPHONE_ENDPOINT)
        iphone_statuses = Delivery.objects.filter(subscription=subscription).values_list("status", flat=True)
        assert list(iphone_statuses) == [DeliveryStatus.GONE, DeliveryStatus.GONE]
        assert subscription.invalid_at == START
        assert subscription.invalid_reason == "HTTP 410"
        assert Notification.objects.filter(kind=NotificationKind.SUBSCRIPTION_INVALID).count() == 1

    def test_failed_is_final(self, caplog: pytest.LogCaptureFixture) -> None:
        """A message refused as malformed is never sent again, and the refusal goes to the log as an error."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(400))
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        # WHEN
        with caplog.at_level(logging.INFO, logger=PROCESSING_LOGGER):
            outcome = send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START]))
        # THEN
        delivery = Delivery.objects.get(pk=delivery_id)
        errors = [record for record in caplog.records if record.levelno == logging.ERROR]
        assert outcome == SendOutcome.FAILED
        assert delivery.status == DeliveryStatus.FAILED
        assert delivery.attempts == 1
        assert delivery.last_http_status == 400
        assert len(errors) == 1
        assert claim_due(Claimant.SERVICE, START + timedelta(hours=1)) == []

    @pytest.mark.parametrize("fails", [True, False], ids=["write-raises", "row-gone"])
    def test_a_refusal_not_recorded_is_not_said_to_be_final(
        self, caplog: pytest.LogCaptureFixture, fails: bool
    ) -> None:
        """Without the write of ``FAILED``, the reason of the refusal is logged without « never sent again »."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        [delivery_id] = claim_due(Claimant.SERVICE, START)

        def interfere(_target: PushTarget) -> None:
            if not fails:
                Delivery.objects.filter(pk=delivery_id).update(claimed_by=Claimant.DETECTION)

        def refuse_the_write(execute: Callable, sql: str, params: object, many: bool, context: object) -> object:
            if fails and sql.startswith("UPDATE") and '"last_http_status"' in sql:
                raise OperationalError("database is locked")
            return execute(sql, params, many, context)

        sender = _HookedSender(interfere, status_result(400))
        # WHEN
        with caplog.at_level(logging.ERROR, logger=PROCESSING_LOGGER), connection.execute_wrapper(refuse_the_write):
            if fails:
                with pytest.raises(OperationalError):
                    send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START]))
            else:
                send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START]))
        # THEN
        assert "HTTP 400" in caplog.text
        assert "never sent again" not in caplog.text

    def test_a_local_refusal_is_not_said_to_come_from_the_push_service(self, caplog: pytest.LogCaptureFixture) -> None:
        """A message refused before any request is logged as not sent, not as refused by the push service."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        local = SendResult(SendOutcome.FAILED, None, None, 0.0, "unusable subscription keys: auth is not a secret")
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, local)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        # WHEN
        with caplog.at_level(logging.ERROR, logger=PROCESSING_LOGGER):
            outcome = send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START]))
        # THEN
        [error] = [record.getMessage() for record in caplog.records]
        assert outcome == SendOutcome.FAILED
        assert error.startswith("Message not sent, refused before any request, never sent again: ")
        assert "unusable subscription keys: auth is not a secret" in error
        assert "notification=" in error
        assert "Push service refused" not in error

    def test_a_redirect_is_logged_as_an_error(self, caplog: pytest.LogCaptureFixture) -> None:
        """A push service that answers with a redirect gives a FAILED delivery and an error that says so."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        redirect = SendResult(
            SendOutcome.FAILED,
            301,
            None,
            0.0,
            "push service answered a redirect (HTTP 301 from web.push.apple.com), not followed",
        )
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, redirect)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        # WHEN
        with caplog.at_level(logging.ERROR, logger=PROCESSING_LOGGER):
            send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START]))
        # THEN
        [error] = [record.getMessage() for record in caplog.records]
        delivery = Delivery.objects.get(pk=delivery_id)
        assert "push service answered a redirect" in error
        assert "HTTP 301" in error
        assert delivery.status == DeliveryStatus.FAILED
        assert delivery.last_http_status == 301

    def test_late_sent_is_never_undone(self) -> None:
        """A delivery sent by the program that took it over stays sent when its first holder ends with a failure."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        now = [START]
        clock = _clock(now)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        fallback_sender = FakePushSender()
        fallback_outcomes: list[SendOutcome | None] = []

        def detection_takes_over(_target: PushTarget) -> None:
            """While the service waits for its push service, the safety net takes the delivery over and sends it."""
            now[0] = START + RESERVATION
            claim_due(Claimant.DETECTION, now[0], min_due_age=FALLBACK_DELAY)
            fallback_outcomes.append(send_claimed(delivery_id, fallback_sender, Claimant.DETECTION, clock))
            now[0] = START + timedelta(seconds=12)

        frozen_sender = _HookedSender(detection_takes_over, status_result(503))
        # WHEN
        outcome = send_claimed(delivery_id, frozen_sender, Claimant.SERVICE, clock)
        # THEN
        delivery = Delivery.objects.get(pk=delivery_id)
        assert fallback_outcomes == [SendOutcome.SENT]
        assert outcome is None
        assert delivery.status == DeliveryStatus.SENT
        assert delivery.sent_by == Claimant.DETECTION
        assert delivery.sent_at == START + RESERVATION
        assert delivery.attempts == 1
        assert delivery.last_http_status == 201

    def test_late_sent_is_recorded_after_a_takeover(self) -> None:
        """A send that succeeds after its delivery was taken over is still recorded: the phone got the message."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        now = [START]
        clock = _clock(now)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        fallback_sender = FakePushSender()
        fallback_sender.respond(IPHONE_ENDPOINT, status_result(503))

        def detection_takes_over_and_fails(_target: PushTarget) -> None:
            """While the service waits for its push service, the safety net takes the delivery over and gets a 503."""
            now[0] = START + RESERVATION
            claim_due(Claimant.DETECTION, now[0], min_due_age=FALLBACK_DELAY)
            send_claimed(delivery_id, fallback_sender, Claimant.DETECTION, clock)
            now[0] = START + timedelta(seconds=12)

        slow_sender = _HookedSender(detection_takes_over_and_fails, status_result(201))
        # WHEN
        outcome = send_claimed(delivery_id, slow_sender, Claimant.SERVICE, clock)
        # THEN
        delivery = Delivery.objects.get(pk=delivery_id)
        assert outcome == SendOutcome.SENT
        assert delivery.status == DeliveryStatus.SENT
        assert delivery.sent_by == Claimant.SERVICE
        assert delivery.sent_at == START + timedelta(seconds=12)
        assert delivery.attempts == 2

    def test_failure_after_a_takeover_by_the_same_program_is_not_recorded(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A failure that ends after the delivery was claimed again, even by the same program, is not recorded."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        now = [START]
        [delivery_id] = claim_due(Claimant.SERVICE, START)

        def service_claims_again(_target: PushTarget) -> None:
            """While the frozen send waits, the service (restarted) claims the delivery again."""
            now[0] = START + RESERVATION
            claim_due(Claimant.SERVICE, now[0])
            now[0] = START + timedelta(seconds=11)

        frozen_sender = _HookedSender(service_claims_again, status_result(503))
        # WHEN
        with caplog.at_level(logging.WARNING, logger=PROCESSING_LOGGER):
            outcome = send_claimed(delivery_id, frozen_sender, Claimant.SERVICE, _clock(now))
        # THEN
        delivery = Delivery.objects.get(pk=delivery_id)
        [warning] = [record.getMessage() for record in caplog.records if record.name == PROCESSING_LOGGER]
        assert outcome is None
        assert delivery.status == DeliveryStatus.SENDING
        assert delivery.claimed_at == START + RESERVATION
        assert delivery.attempts == 0
        assert "retry not recorded" in warning

    def test_gone_from_a_stale_holder_leaves_the_subscription_valid(self) -> None:
        """A 410 that ends after the delivery was taken over neither invalidates the subscription nor warns anyone."""
        # GIVEN
        make_phone("iPhone")
        make_phone("Pixel")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        now = [START]
        claim_due(Claimant.SERVICE, START)
        iphone_delivery = Delivery.objects.get(notification=alert, subscription__phone__name="iPhone")

        def detection_takes_over(_target: PushTarget) -> None:
            """While the service waits for its push service, the safety net takes the delivery over."""
            now[0] = START + RESERVATION
            claim_due(Claimant.DETECTION, now[0], min_due_age=FALLBACK_DELAY)

        frozen_sender = _HookedSender(detection_takes_over, status_result(410))
        # WHEN
        outcome = send_claimed(iphone_delivery.pk, frozen_sender, Claimant.SERVICE, _clock(now))
        # THEN
        iphone_delivery.refresh_from_db()
        assert outcome is None
        assert iphone_delivery.status == DeliveryStatus.SENDING
        assert iphone_delivery.claimed_by == Claimant.DETECTION
        assert PushSubscription.objects.get(phone__name="iPhone").is_valid
        assert not Notification.objects.filter(kind=NotificationKind.SUBSCRIPTION_INVALID).exists()

    def test_skips_a_delivery_claimed_again_by_the_same_program_before_its_turn(self) -> None:
        """A delivery claimed again after its claim went stale is not sent under the old claim, even by its program."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        claim_due(Claimant.SERVICE, START + RESERVATION)
        sender = FakePushSender()
        # WHEN
        outcome = send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START + RESERVATION]), claimed_at=START)
        # THEN
        delivery = Delivery.objects.get(pk=delivery_id)
        assert outcome is None
        assert sender.sent == []
        assert delivery.claimed_at == START + RESERVATION

    def test_logs_an_attempt_even_if_its_result_cannot_be_written(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """An attempt that reached the push service is in the log even when the database refuses its result."""
        # GIVEN
        make_phone("iPhone")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        monkeypatch.setattr(processing, "SENT_WRITE_WINDOW_S", 0.0)
        # WHEN / THEN
        with (
            caplog.at_level(logging.INFO, logger=PROCESSING_LOGGER),
            connection.execute_wrapper(_RefusesWrites(10)),
            pytest.raises(OperationalError),
        ):
            send_claimed(delivery_id, FakePushSender(), Claimant.SERVICE, _clock([START]))
        [line, _error] = [record.getMessage() for record in caplog.records if record.name == PROCESSING_LOGGER]
        assert f"notification={alert.pk.hex}" in line
        assert "outcome=sent" in line

    # Outside the transaction of the test, as in production: a refused write would mark that transaction for rollback.
    @pytest.mark.django_db(transaction=True)
    def test_writes_a_sent_result_again_while_the_database_refuses(self, caplog: pytest.LogCaptureFixture) -> None:
        """A 201 whose write is refused twice is written at the third try: the delivery is not sent again."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        sender = FakePushSender()
        refuses = _RefusesWrites(2)
        # WHEN
        with caplog.at_level(logging.WARNING, logger=PROCESSING_LOGGER), connection.execute_wrapper(refuses):
            outcome = send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START]))
        # THEN
        delivery = Delivery.objects.get(pk=delivery_id)
        assert refuses.refused == 2
        assert outcome == SendOutcome.SENT
        assert delivery.status == DeliveryStatus.SENT
        assert delivery.attempts == 1
        assert len(sender.sent) == 1
        assert [record for record in caplog.records if record.name == PROCESSING_LOGGER] == []

    @pytest.mark.django_db(transaction=True)
    def test_logs_an_error_when_a_sent_result_cannot_be_written_at_all(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A 201 that the database keeps refusing: an ERROR names the delivery, and the delivery stays claimed."""
        # GIVEN
        make_phone("iPhone")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        monkeypatch.setattr(processing, "SENT_WRITE_WINDOW_S", 0.3)
        refuses = _RefusesWrites(1000)
        # WHEN
        with (
            caplog.at_level(logging.ERROR, logger=PROCESSING_LOGGER),
            connection.execute_wrapper(refuses),
            pytest.raises(OperationalError),
        ):
            send_claimed(delivery_id, FakePushSender(), Claimant.SERVICE, _clock([START]))
        # THEN
        [error] = [record.getMessage() for record in caplog.records if record.name == PROCESSING_LOGGER]
        assert refuses.refused >= 2
        assert f"notification={alert.pk.hex}" in error
        assert "could not be written" in error
        assert "sent again" in error
        assert Delivery.objects.get(pk=delivery_id).status == DeliveryStatus.SENDING

    def test_skips_a_delivery_taken_over_before_its_turn(self) -> None:
        """A claimed delivery taken over by another program before it was sent is not sent a second time."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        claim_due(Claimant.DETECTION, START + RESERVATION, min_due_age=FALLBACK_DELAY)
        sender = FakePushSender()
        # WHEN
        outcome = send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START + RESERVATION]))
        # THEN
        delivery = Delivery.objects.get(pk=delivery_id)
        assert outcome is None
        assert sender.sent == []
        assert delivery.status == DeliveryStatus.SENDING
        assert delivery.claimed_by == Claimant.DETECTION

    def test_unexpected_error_is_retried(self, caplog: pytest.LogCaptureFixture) -> None:
        """An error raised by the sender itself is logged and the delivery tried again, without any endpoint."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        sender = _BrokenSender(RuntimeError("x" * 400))
        # WHEN
        with caplog.at_level(logging.INFO, logger=PROCESSING_LOGGER):
            outcome = send_claimed(delivery_id, sender, Claimant.SERVICE, _clock([START]))
        # THEN
        delivery = Delivery.objects.get(pk=delivery_id)
        errors = [record for record in caplog.records if record.levelno == logging.ERROR]
        assert outcome == SendOutcome.RETRY
        assert delivery.status == DeliveryStatus.PENDING
        assert delivery.next_attempt_at == START + timedelta(seconds=1)
        assert delivery.attempts == 1
        assert delivery.last_http_status is None
        assert delivery.last_error == ("RuntimeError: " + "x" * 400)[:300]
        assert len(errors) == 1
        assert errors[0].exc_info is not None
        assert IPHONE_ENDPOINT not in caplog.text

    def test_logs_urgency_high_for_alerts(self, caplog: pytest.LogCaptureFixture) -> None:
        """Each attempt writes one line that names the delivery, with urgency=high for an alert, never its endpoint."""
        # GIVEN
        iphone = make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        alert = enqueue(NotificationKind.CRY, START, now=START)
        [delivery_id] = claim_due(Claimant.SERVICE, START)
        # WHEN
        with caplog.at_level(logging.INFO, logger=PROCESSING_LOGGER):
            send_claimed(delivery_id, FakePushSender(), Claimant.SERVICE, _clock([START]))
        # THEN
        [line] = [record.getMessage() for record in caplog.records if record.name == PROCESSING_LOGGER]
        assert "urgency=high" in line
        assert f"notification={alert.pk.hex}" in line
        assert "kind=cry" in line
        assert f"phone={iphone.pk}" in line
        assert "ttl=600" in line
        assert "http_status=201" in line
        assert "claimant=service" in line
        assert "duration_ms=" in line
        assert IPHONE_ENDPOINT not in caplog.text


@pytest.mark.django_db
class TestAddressChangedDuringSend:
    """The browser subscribes again while a message is on its way to its old address."""

    NEW_ENDPOINT = "https://web.push.apple.com/new"

    @pytest.mark.parametrize("code", [410, 404, 403, 400, 500])
    def test_a_refusal_of_the_old_address_leaves_the_delivery_due_for_the_new_one(self, code: int) -> None:
        """Neither the subscription nor the delivery is given up: it is tried again at once."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        make_phone("Pixel")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        delivery = Delivery.objects.get(notification=alert, subscription__phone__name="iPhone")
        claim_due(Claimant.SERVICE, START)

        def subscribes_again(_target: PushTarget) -> None:
            PushSubscription.objects.filter(pk=delivery.subscription_id).update(endpoint=self.NEW_ENDPOINT)

        # WHEN
        send_claimed(
            delivery.pk, _HookedSender(subscribes_again, status_result(code)), Claimant.SERVICE, _clock([START])
        )
        # THEN
        delivery.refresh_from_db()
        assert (delivery.status, delivery.next_attempt_at, delivery.claimed_by) == (DeliveryStatus.PENDING, START, "")
        assert delivery.attempts == 1
        assert PushSubscription.objects.get(pk=delivery.subscription_id).is_valid
        assert not Notification.objects.filter(kind=NotificationKind.SUBSCRIPTION_INVALID).exists()

    @pytest.mark.parametrize("changed", [True, False])
    def test_says_never_sent_again_only_when_it_is_so(self, caplog: pytest.LogCaptureFixture, changed: bool) -> None:
        """A refusal of the old address is a warning: the delivery is tried again."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        alert = enqueue(NotificationKind.CRY, START, now=START)
        delivery = Delivery.objects.get(notification=alert)
        claim_due(Claimant.SERVICE, START)

        def maybe_subscribes_again(_target: PushTarget) -> None:
            if changed:
                PushSubscription.objects.update(endpoint=self.NEW_ENDPOINT)

        sender = _HookedSender(maybe_subscribes_again, status_result(400))
        # WHEN
        with caplog.at_level(logging.INFO, logger=PROCESSING_LOGGER):
            send_claimed(delivery.pk, sender, Claimant.SERVICE, _clock([START]))
        # THEN
        levels = {record.levelno for record in caplog.records if record.levelno >= logging.WARNING}
        assert levels == {logging.WARNING if changed else logging.ERROR}
        assert ("never sent again" in caplog.text) is not changed
        assert ("address changed" in caplog.text) is changed
        # A network error leads to the changed address too: the message was not taken, nothing says it was refused.
        assert ("not taken" in caplog.text) is changed
        assert "web.push.apple.com" not in caplog.text

    def test_a_delivery_moved_to_another_row_of_the_same_address_invalidates_that_row(self) -> None:
        """The dead address now belongs to another row: that one is invalidated."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        heir = make_phone("Laptop")
        alert = enqueue(NotificationKind.CRY, START, now=START, to=[Phone.objects.get(name="iPhone")])
        delivery = Delivery.objects.get(notification=alert)
        claim_due(Claimant.SERVICE, START)

        def moves(_target: PushTarget) -> None:
            PushSubscription.objects.filter(pk=delivery.subscription_id).update(endpoint=self.NEW_ENDPOINT)
            PushSubscription.objects.filter(phone=heir).update(endpoint=IPHONE_ENDPOINT)
            Delivery.objects.filter(pk=delivery.pk).update(subscription=PushSubscription.objects.get(phone=heir))

        # WHEN
        send_claimed(delivery.pk, _HookedSender(moves, status_result(410)), Claimant.SERVICE, _clock([START]))
        # THEN
        delivery.refresh_from_db()
        assert delivery.status == DeliveryStatus.GONE
        assert not PushSubscription.objects.get(phone=heir).is_valid


@pytest.mark.django_db
class TestExpireOverdue:
    def test_expires_once_the_retries_have_reached_the_deadline(self, caplog: pytest.LogCaptureFixture) -> None:
        """A push service down past the TTL: tried until the next try would pass the deadline, then expired."""
        # GIVEN
        iphone = make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        alert = enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, *[status_result(503)] * 50)
        now = [START]
        clock = _clock(now)
        last_attempt_at = START
        # WHEN
        with caplog.at_level(logging.WARNING, logger=PROCESSING_LOGGER):
            for _ in range(50):
                if expire_overdue(now[0]):
                    break
                process_due(sender, Claimant.SERVICE, clock)
                last_attempt_at = now[0]
                now[0] = Delivery.objects.get().next_attempt_at
        # THEN
        delivery = Delivery.objects.get()
        [warning] = [record.getMessage() for record in caplog.records if record.name == PROCESSING_LOGGER]
        assert delivery.status == DeliveryStatus.EXPIRED
        assert delivery.attempts == len(sender.sent) >= 3
        assert last_attempt_at <= alert.deadline_at < now[0]
        assert warning == (
            f"Delivery expired, tried without success until its deadline: notification={alert.pk.hex} kind=cry "
            f"phone={iphone.pk} urgency=high ttl=600 attempts={delivery.attempts}"
        )

    def test_does_not_expire_while_the_retries_are_before_the_deadline(self) -> None:
        """A clock jump past the deadline does not expire a delivery whose next try is still before it: it is tried."""
        # GIVEN
        make_phone("iPhone")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        Delivery.objects.update(attempts=3, next_attempt_at=START + timedelta(seconds=7))
        jumped = alert.deadline_at + timedelta(hours=13)
        # WHEN
        expired = expire_overdue(jumped)
        # THEN
        delivery = Delivery.objects.get()
        assert expired == 0
        assert delivery.status == DeliveryStatus.PENDING
        assert claim_due(Claimant.SERVICE, jumped) == [delivery.pk]

    @pytest.mark.parametrize(
        ("next_attempt_offset", "expired"),
        [
            pytest.param(timedelta(microseconds=-1), 0, id="just-before-the-deadline"),
            pytest.param(timedelta(0), 1, id="at-the-deadline"),
            pytest.param(timedelta(seconds=3), 1, id="after-the-deadline"),
        ],
    )
    def test_expires_when_the_next_try_is_not_before_the_deadline(
        self, next_attempt_offset: timedelta, expired: int
    ) -> None:
        """The retry schedule has reached the deadline when the next try is at it or after it, not before."""
        # GIVEN
        make_phone("iPhone")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        Delivery.objects.update(attempts=3, next_attempt_at=alert.deadline_at + next_attempt_offset)
        # WHEN
        result = expire_overdue(alert.deadline_at + timedelta(seconds=10))
        # THEN
        assert result == expired

    def test_a_stale_reservation_before_the_deadline_is_taken_over_not_expired(self) -> None:
        """A sender that died while the next try was before the deadline leaves the delivery to be tried again."""
        # GIVEN
        make_phone("iPhone")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        Delivery.objects.update(attempts=3, next_attempt_at=START + timedelta(seconds=7))
        claim_due(Claimant.SERVICE, START + timedelta(seconds=7))
        jumped = alert.deadline_at + timedelta(hours=13)
        # WHEN
        expired = expire_overdue(jumped)
        taken = claim_due(Claimant.SERVICE, jumped)
        # THEN
        assert expired == 0
        assert taken == [Delivery.objects.get().pk]

    def test_does_not_expire_before_three_attempts(self) -> None:
        """A clock jump 2 h past the deadline does not expire an alert tried only once: it is tried again."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        alert = enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(503))
        process_due(sender, Claimant.SERVICE, _clock([START]))
        jumped = alert.deadline_at + timedelta(hours=2)
        # WHEN
        expired = expire_overdue(jumped)
        # THEN
        delivery = Delivery.objects.get()
        assert expired == 0
        assert delivery.status == DeliveryStatus.PENDING
        assert delivery.attempts == 1
        assert claim_due(Claimant.SERVICE, jumped) == [delivery.pk]

    def test_leaves_a_fresh_reservation_to_its_sender(self) -> None:
        """An overdue delivery being sent expires only once its reservation is 10 s old."""
        # GIVEN
        make_phone("iPhone")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        Delivery.objects.update(attempts=3, next_attempt_at=alert.deadline_at)
        claim_due(Claimant.SERVICE, alert.deadline_at)
        # WHEN
        while_sending = expire_overdue(alert.deadline_at + timedelta(seconds=1))
        once_stale = expire_overdue(alert.deadline_at + RESERVATION)
        # THEN
        assert while_sending == 0
        assert once_stale == 1
        assert Delivery.objects.get().status == DeliveryStatus.EXPIRED


@pytest.mark.django_db
class TestProcessDue:
    def test_sends_every_due_delivery_and_counts_them(self) -> None:
        """Every due delivery is sent and recorded, the others wait, and the count says how many were tried."""
        # GIVEN
        make_phone("iPhone")
        make_phone("Pixel")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        later = enqueue(NotificationKind.TEST, START, now=START + timedelta(seconds=5))
        sender = FakePushSender()
        # WHEN
        attempted = process_due(sender, Claimant.SERVICE, _clock([START + timedelta(seconds=1)]))
        # THEN
        alert_deliveries = Delivery.objects.filter(notification=alert)
        later_statuses = Delivery.objects.filter(notification=later).values_list("status", flat=True)
        assert attempted == 2
        assert len(sender.sent) == 2
        assert [delivery.status for delivery in alert_deliveries] == [DeliveryStatus.SENT, DeliveryStatus.SENT]
        assert [delivery.sent_by for delivery in alert_deliveries] == [Claimant.SERVICE, Claimant.SERVICE]
        assert list(later_statuses) == [DeliveryStatus.PENDING, DeliveryStatus.PENDING]

    def test_a_send_waiting_its_turn_is_not_taken_over(self) -> None:
        """A delivery that waited behind a slow send renews its claim when sent: the safety net does not send it too."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        make_phone("Pixel", endpoint=PIXEL_ENDPOINT)
        alert = enqueue(NotificationKind.CRY, START, now=START)
        now = [START]
        clock = _clock(now)
        fallback_sender = FakePushSender()

        def slow_push_service(target: PushTarget) -> None:
            """The iPhone gets its answer in 7 s; while the Pixel waits for its own, the safety net looks at 10 s."""
            if target.endpoint == IPHONE_ENDPOINT:
                now[0] = START + timedelta(seconds=7)
                return
            now[0] = START + RESERVATION
            taken = claim_due(Claimant.DETECTION, now[0], notification_ids=[alert.pk], min_due_age=FALLBACK_DELAY)
            for delivery_id in taken:
                send_claimed(delivery_id, fallback_sender, Claimant.DETECTION, clock)
            now[0] = START + timedelta(seconds=14)

        service_sender = _HookedSender(slow_push_service, sent_result())
        # WHEN
        process_due(service_sender, Claimant.SERVICE, clock)
        # THEN
        pixel_delivery = Delivery.objects.get(subscription__endpoint=PIXEL_ENDPOINT)
        assert fallback_sender.sent == []
        assert pixel_delivery.status == DeliveryStatus.SENT
        assert pixel_delivery.sent_by == Claimant.SERVICE
        assert pixel_delivery.attempts == 1

    def test_counts_only_the_sends_made(self) -> None:
        """A claimed delivery taken over before its turn is not sent, and not counted."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        second = enqueue(NotificationKind.WHIMPER, START, now=START)
        now = [START]
        clock = _clock(now)
        fallback_sender = FakePushSender()

        def detection_takes_the_second_over(_target: PushTarget) -> None:
            """The first send lasts 10 s: meanwhile the safety net takes the second delivery over and sends it."""
            if fallback_sender.sent:
                return
            now[0] = START + RESERVATION
            taken = claim_due(Claimant.DETECTION, now[0], notification_ids=[second.pk], min_due_age=FALLBACK_DELAY)
            for delivery_id in taken:
                send_claimed(delivery_id, fallback_sender, Claimant.DETECTION, clock)

        service_sender = _HookedSender(detection_takes_the_second_over, sent_result())
        # WHEN
        attempted = process_due(service_sender, Claimant.SERVICE, clock)
        # THEN
        assert attempted == 1
        assert len(fallback_sender.sent) == 1
        assert Delivery.objects.get(notification=second).sent_by == Claimant.DETECTION

    @pytest.mark.django_db(transaction=True)
    def test_sends_in_the_pool_and_waits_for_them(self) -> None:
        """With a pool, the sends run in its thread, and are all recorded when the call returns."""
        # GIVEN
        make_phone("iPhone")
        make_phone("Pixel")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        sending_threads: list[str] = []
        sender = _HookedSender(lambda _target: sending_threads.append(threading.current_thread().name), sent_result())
        # WHEN
        with ThreadPoolExecutor(1, thread_name_prefix="pool") as pool:
            attempted = process_due(sender, Claimant.SERVICE, _clock([START]), pool=pool)
            statuses = list(Delivery.objects.filter(notification=alert).values_list("status", flat=True))
            # Django opens one connection per thread: the pool's thread closes its own.
            pool.submit(connections.close_all).result()
        # THEN
        assert attempted == 2
        assert statuses == [DeliveryStatus.SENT, DeliveryStatus.SENT]
        assert len(sending_threads) == 2
        assert all(name.startswith("pool") for name in sending_threads)

    @pytest.mark.django_db(transaction=True)
    def test_gives_on_wait_to_the_wait_for_the_sends(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without this link, the service would give no sign of life during a long send, and be killed."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        given: list[Callable[[], None] | None] = []

        def captures(futures: list[Future[object]], on_wait: Callable[[], None] | None) -> None:
            """Keep the callback, and let the sends end."""
            given.append(on_wait)
            for future in futures:
                future.result()

        monkeypatch.setattr(processing, "wait_for_sends", captures)

        def on_wait() -> None:
            """The callback of the caller."""

        # WHEN
        with ThreadPoolExecutor(1) as pool:
            process_due(FakePushSender(), Claimant.SERVICE, _clock([START]), pool=pool, on_wait=on_wait)
            # Django opens one connection per thread: the pool's thread closes its own.
            pool.submit(connections.close_all).result()
        # THEN
        assert given == [on_wait]


@pytest.mark.django_db
class TestClockSetBack:
    """The clock of the Pi goes back: a synchronisation, or a restart with the last time saved."""

    @pytest.mark.parametrize("attempts", [pytest.param(0, id="never-tried"), pytest.param(1, id="tried-once")])
    def test_a_waiting_delivery_leaves_at_once(self, caplog: pytest.LogCaptureFixture, attempts: int) -> None:
        """An alert queued, or waiting for its next try, does not wait for the clock to catch up."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, *[status_result(503)] * attempts)
        now = [START]
        for _ in range(attempts):
            process_due(sender, Claimant.SERVICE, _clock(now))
        now[0] = START - timedelta(hours=1)
        # WHEN
        with caplog.at_level(logging.WARNING, logger=PROCESSING_LOGGER):
            attempted = process_due(sender, Claimant.SERVICE, _clock(now))
            process_due(sender, Claimant.SERVICE, _clock(now))
        # THEN
        assert attempted == 1
        assert Delivery.objects.get().status == DeliveryStatus.SENT
        assert [record.message for record in caplog.records if "set back" in record.message] == [
            "The clock was set back, now dated of this moment: 1 notifications, 0 next tries, 0 claims"
        ]

    def test_the_deadline_follows(self) -> None:
        """The notification lasts its TTL from now on, not one hour more, and keeps the time of its event."""
        # GIVEN
        make_phone("iPhone")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        set_back = START - timedelta(hours=1)
        # WHEN
        claim_due(Claimant.SERVICE, set_back)
        # THEN
        alert.refresh_from_db()
        assert alert.created_at == set_back
        assert alert.deadline_at == set_back + timedelta(seconds=alert.ttl_s)
        assert alert.event_at == START

    def test_the_tries_stay_one_backoff_apart(self) -> None:
        """A push service still down after the jump is not called at each round."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, *[status_result(503)] * 100)
        set_back = START - timedelta(hours=1)
        # WHEN
        for step in range(40):
            process_due(sender, Claimant.SERVICE, _clock([set_back + timedelta(seconds=step * 0.25)]))
        # THEN
        # At 0, 1, 3 and 7 s.
        assert len(sender.sent) == 4

    def test_the_claim_of_a_dead_sender_is_taken_over_after_10_s(self) -> None:
        """A program that died after its claim holds the delivery for one reservation, not until the clock is back."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        delivery_ids = claim_due(Claimant.SERVICE, START)
        set_back = START - timedelta(hours=1)
        # WHEN
        at_once = claim_due(Claimant.DETECTION, set_back)
        after_10_s = claim_due(Claimant.DETECTION, set_back + RESERVATION)
        # THEN
        assert at_once == []
        assert after_10_s == delivery_ids

    def test_a_send_under_way_is_not_made_twice(self) -> None:
        """The clock goes back while the push service answers: the safety net leaves the delivery to its sender."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        now = [START]
        clock = _clock(now)
        fallback_sender = FakePushSender()

        def clock_goes_back(_target: PushTarget) -> None:
            """The safety net looks right after the jump, then 8 s later, the longest a send lasts."""
            for since_jump_s in (0, 8):
                now[0] = START - timedelta(hours=1) + timedelta(seconds=since_jump_s)
                process_due(fallback_sender, Claimant.DETECTION, clock, min_due_age=FALLBACK_DELAY)

        # WHEN
        process_due(_HookedSender(clock_goes_back, sent_result()), Claimant.SERVICE, clock)
        # THEN
        delivery = Delivery.objects.get()
        assert fallback_sender.sent == []
        assert delivery.status == DeliveryStatus.SENT
        assert delivery.sent_by == Claimant.SERVICE

    def test_a_date_a_few_seconds_ahead_is_not_a_jump(self) -> None:
        """Another program may queue or claim right after this one read the clock: nothing is touched."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        claim_due(Claimant.SERVICE, START)
        waiting = enqueue(NotificationKind.WHIMPER, START, now=START)
        # WHEN
        claimed = claim_due(Claimant.DETECTION, START - timedelta(seconds=5))
        # THEN
        waiting.refresh_from_db()
        assert claimed == []
        assert waiting.created_at == START
        assert Delivery.objects.get(status=DeliveryStatus.SENDING).claimed_at == START

    def test_a_finished_notification_keeps_its_dates(self) -> None:
        """A notification already sent is a trace: the jump does not rewrite it."""
        # GIVEN
        make_phone("iPhone")
        alert = enqueue(NotificationKind.CRY, START, now=START)
        process_due(FakePushSender(), Claimant.SERVICE, _clock([START]))
        # WHEN
        claim_due(Claimant.SERVICE, START - timedelta(hours=1))
        # THEN
        alert.refresh_from_db()
        assert alert.created_at == START

    @pytest.mark.parametrize(
        "sender",
        [
            pytest.param(_BrokenSender(ConnectionError("no network")), id="no-network"),
            pytest.param(_HookedSender(lambda _target: None, status_result(403)), id="token-refused"),
        ],
    )
    def test_a_clock_ahead_for_a_moment_does_not_hold_an_alert(self, sender: PushSender) -> None:
        """An alert tried once while the clock was one hour ahead is tried again as soon as the clock is right."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        process_due(sender, Claimant.SERVICE, _clock([START + timedelta(hours=1)]))
        # WHEN
        attempted = process_due(FakePushSender(), Claimant.SERVICE, _clock([START + timedelta(seconds=1)]))
        # THEN
        assert attempted == 1
        assert Delivery.objects.get().status == DeliveryStatus.SENT

    def test_a_message_older_than_the_jump_leaves_at_once(self) -> None:
        """Internet comes back after two hours and the clock goes back by one: the message does not wait one hour."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.MIC_FAILED, START, now=START)
        now = [START + timedelta(hours=2)]
        process_due(_BrokenSender(ConnectionError("no network")), Claimant.SERVICE, _clock(now))
        now[0] -= timedelta(hours=1)
        # WHEN
        attempted = process_due(FakePushSender(), Claimant.SERVICE, _clock(now))
        # THEN
        assert attempted == 1

    @pytest.mark.parametrize(
        ("retry_after_s", "waited_s"),
        [pytest.param(200.0, 200, id="before-the-deadline"), pytest.param(3600.0, 600, id="cut-at-the-deadline")],
    )
    def test_a_long_retry_after_is_kept(self, retry_after_s: float, waited_s: int) -> None:
        """A wait asked for by the push service, up to the deadline, is not taken for a jump of the clock."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        sender = FakePushSender()
        sender.respond(IPHONE_ENDPOINT, status_result(503, retry_after_s=retry_after_s))
        process_due(sender, Claimant.SERVICE, _clock([START]))
        # WHEN
        attempted = [
            process_due(sender, Claimant.SERVICE, _clock([START + timedelta(seconds=elapsed_s)]))
            for elapsed_s in (1, waited_s - 1, waited_s)
        ]
        # THEN
        assert attempted == [0, 0, 1]

    def test_the_backoff_without_a_network_is_kept(self) -> None:
        """With the clock right and no network, the rounds of one minute do not try more often than the backoff."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        sender = _BrokenSender(ConnectionError("no network"))
        # WHEN
        attempted = [
            process_due(sender, Claimant.SERVICE, _clock([START + timedelta(seconds=step * 0.25)]))
            for step in range(240)
        ]
        # THEN
        # At 0, 1, 3, 7, 15 and 31 s.
        assert sum(attempted) == 6

    def test_a_round_with_nothing_to_do_writes_nothing(self) -> None:
        """An idle round only reads: it neither waits for the write lock nor fails on a read-only card."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.CRY, START, now=START)
        process_due(FakePushSender(), Claimant.SERVICE, _clock([START]))
        # WHEN
        with CaptureQueriesContext(connection) as queries:
            claim_due(Claimant.SERVICE, START + timedelta(seconds=1))
        # THEN
        assert [query["sql"] for query in queries if not query["sql"].startswith("SELECT")] == []

    def test_a_wait_planned_by_another_program_is_kept(self) -> None:
        """The safety net corrected the dates, tried and failed since the lookup: its wait before the next try stays."""
        # GIVEN
        make_phone("iPhone", endpoint=IPHONE_ENDPOINT)
        enqueue(NotificationKind.CRY, START, now=START)
        set_back = START - timedelta(hours=1)
        fallback_sender = FakePushSender()
        fallback_sender.respond(IPHONE_ENDPOINT, status_result(503))
        interfering = [True]

        def detection_goes_first(execute: Callable, sql: str, params: object, many: bool, context: object) -> object:
            """Let the safety net make a whole round right before the first write of the service."""
            if sql.startswith("UPDATE") and interfering:
                interfering.clear()
                process_due(fallback_sender, Claimant.DETECTION, _clock([set_back]))
            return execute(sql, params, many, context)

        # WHEN
        with connection.execute_wrapper(detection_goes_first):
            claimed = claim_due(Claimant.SERVICE, set_back)
        # THEN
        assert len(fallback_sender.sent) == 1
        assert claimed == []
        assert Delivery.objects.get().next_attempt_at == set_back + timedelta(seconds=1)
