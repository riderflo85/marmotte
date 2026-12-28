import logging
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.queue import is_sending
from marmotte.notifications.utils.queue import recipients
from marmotte.notifications.utils.queue import remove_recipient
from marmotte.notifications.utils.queue import valid_subscriptions
from marmotte.phones.models import Phone


def _phone_ids_of(notification: Notification) -> list[int]:
    """Return the identifiers of the phones a notification is queued for, in order."""
    deliveries = Delivery.objects.filter(notification=notification).order_by("subscription__phone_id")
    return list(deliveries.values_list("subscription__phone_id", flat=True))


@pytest.mark.django_db
class TestRecipients:
    def test_recipients_skip_muted_and_invalid(self) -> None:
        """Only the phones that receive the alerts and have a valid subscription are recipients."""
        # GIVEN
        recipient = make_phone("iPhone")
        make_phone("Pixel", receives_alerts=False)
        invalidated = make_phone("iPad")
        PushSubscription.objects.filter(phone=invalidated).update(invalid_at=timezone.now(), invalid_reason="HTTP 410")
        # WHEN
        result = recipients()
        # THEN
        assert result == [recipient]

    def test_recipients_skip_phones_without_subscription(self) -> None:
        """A phone that has no subscription is not a recipient."""
        # GIVEN
        recipient = make_phone("iPhone")
        Phone.objects.create(name="Pixel", receives_alerts=True)
        # WHEN
        result = recipients()
        # THEN
        assert result == [recipient]


@pytest.mark.django_db
class TestEnqueueDays:
    def test_the_number_of_days_is_written_in_the_text(self) -> None:
        """``days`` reaches the text of the notification."""
        # GIVEN
        phone = make_phone("iPhone")
        # WHEN
        notification = enqueue(NotificationKind.DEVICE_ABSENT, timezone.now(), to=[phone], phone_name="iPad", days=9)
        # THEN
        assert "depuis 9 jours" in notification.body


@pytest.mark.django_db
class TestValidSubscriptions:
    def test_returns_the_valid_subscriptions_of_the_phones_ordered_by_phone(self) -> None:
        """The subscriptions of the given phones that were not invalidated, by phone, the others left out."""
        # GIVEN
        first = make_phone("iPhone")
        invalidated = make_phone("iPad")
        PushSubscription.objects.filter(phone=invalidated).update(invalid_at=timezone.now(), invalid_reason="HTTP 410")
        third = make_phone("Pixel")
        make_phone("Not asked")
        # WHEN
        subscriptions = list(valid_subscriptions([third, invalidated, first]))
        # THEN
        assert [subscription.phone_id for subscription in subscriptions] == [first.pk, third.pk]

    def test_nothing_for_no_phone(self) -> None:
        """Without any phone, there is no subscription."""
        # GIVEN
        make_phone("iPhone")
        # WHEN
        subscriptions = list(valid_subscriptions([]))
        # THEN
        assert subscriptions == []


@pytest.mark.django_db
class TestEnqueue:
    def test_creates_one_pending_delivery_per_recipient(self) -> None:
        """Each recipient gets a pending delivery, due at once, until the end of the alert's time to live."""
        # GIVEN
        first = make_phone("iPhone")
        second = make_phone("Pixel")
        now = timezone.now()
        # WHEN
        notification = enqueue(NotificationKind.CRY, now, now=now)
        # THEN
        notification.refresh_from_db()
        deliveries = list(Delivery.objects.filter(notification=notification))
        assert _phone_ids_of(notification) == [first.pk, second.pk]
        assert [delivery.status for delivery in deliveries] == [DeliveryStatus.PENDING, DeliveryStatus.PENDING]
        assert [delivery.next_attempt_at for delivery in deliveries] == [now, now]
        assert notification.title == "Bébé pleure"
        assert notification.created_at == now
        assert notification.deadline_at == now + timedelta(seconds=600)

    def test_enqueue_without_time(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
        """A notification queued while the clock is not set holds no time."""
        # GIVEN: the folder of systemd-timesyncd, without the file of a synchronisation.
        monkeypatch.setattr("marmotte.common.clock_sync.TIMESYNC_DIR", tmp_path)
        # WHEN
        notification = enqueue(NotificationKind.CRY, timezone.now())
        # THEN
        notification.refresh_from_db()
        assert notification.body == "L'heure du babyphone n'est pas encore réglée"

    def test_recipients_are_frozen_at_enqueue(self) -> None:
        """A phone added after a notification was queued gets nothing, even when the notification is replayed."""
        # GIVEN
        first = make_phone("iPhone")
        now = timezone.now()
        notification_id = uuid4()
        enqueue(NotificationKind.CRY, now, now=now, notification_id=notification_id)
        make_phone("Pixel")
        # WHEN
        replayed = enqueue(NotificationKind.CRY, now, now=now + timedelta(seconds=1), notification_id=notification_id)
        # THEN
        assert _phone_ids_of(replayed) == [first.pk]

    def test_skips_an_invalid_subscription_of_the_given_phones(self) -> None:
        """A phone named as recipient gets nothing if its subscription is invalid."""
        # GIVEN
        valid = make_phone("iPhone")
        invalidated = make_phone("Pixel")
        PushSubscription.objects.filter(phone=invalidated).update(invalid_at=timezone.now(), invalid_reason="HTTP 404")
        now = timezone.now()
        # WHEN
        notification = enqueue(NotificationKind.TEST, now, now=now, to=[valid, invalidated])
        # THEN
        assert _phone_ids_of(notification) == [valid.pk]

    def test_replayed_id_creates_nothing(self) -> None:
        """Queuing the same notification identifier twice returns the first notification and adds nothing."""
        # GIVEN
        make_phone("iPhone")
        make_phone("Pixel")
        now = timezone.now()
        notification_id = uuid4()
        first = enqueue(NotificationKind.CRY, now, now=now, notification_id=notification_id)
        # WHEN
        replayed = enqueue(NotificationKind.CRY, now, now=now + timedelta(seconds=1), notification_id=notification_id)
        # THEN
        assert first.pk == notification_id
        assert replayed.pk == notification_id
        assert replayed.created_at == now
        assert Notification.objects.count() == 1
        assert Delivery.objects.count() == 2

    def test_zero_recipient_still_writes_the_notification(self, caplog: pytest.LogCaptureFixture) -> None:
        """A notification without any recipient is still written, with a warning in the log."""
        # GIVEN
        endpoint = "https://web.push.apple.com/dead-subscription"
        phone = make_phone("iPhone", endpoint=endpoint)
        PushSubscription.objects.filter(phone=phone).update(invalid_at=timezone.now(), invalid_reason="HTTP 410")
        now = timezone.now()
        # WHEN
        with caplog.at_level(logging.WARNING, logger="marmotte.notifications.utils.queue"):
            notification = enqueue(NotificationKind.CRY, now, now=now, to=[phone])
        # THEN
        warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
        assert Notification.objects.filter(pk=notification.pk).exists()
        assert Delivery.objects.count() == 0
        assert len(warnings) == 1
        assert f"notification={notification.pk.hex}" in warnings[0].getMessage()
        assert "kind=cry" in warnings[0].getMessage()
        assert str(notification.pk) not in warnings[0].getMessage()
        assert endpoint not in caplog.text


@pytest.mark.django_db
class TestRemoveRecipient:
    def test_last_message_goes_to_the_removed_phone_only(self) -> None:
        """The removed phone stops receiving the alerts and is the only one told so."""
        # GIVEN
        staying = make_phone("iPhone")
        removed = make_phone("Pixel")
        now = timezone.now()
        # WHEN
        notification = remove_recipient(removed, now=now)
        # THEN
        removed.refresh_from_db()
        assert removed.receives_alerts is False
        assert notification.kind == NotificationKind.RECIPIENT_REMOVED
        assert _phone_ids_of(notification) == [removed.pk]
        assert recipients() == [staying]


@pytest.mark.django_db
class TestIsSending:
    @pytest.mark.parametrize(
        ("status", "expected"),
        [
            (DeliveryStatus.PENDING, True),
            (DeliveryStatus.SENDING, True),
            (DeliveryStatus.SENT, False),
            (DeliveryStatus.FAILED, False),
        ],
    )
    def test_follows_the_deliveries_of_the_kind(self, status: DeliveryStatus, expected: bool) -> None:
        """A kind is being sent while one of its deliveries is not over; the other kinds do not count."""
        # GIVEN
        make_phone("iPhone")
        enqueue(NotificationKind.NEST_ERASED, timezone.now())
        Delivery.objects.update(status=status)
        enqueue(NotificationKind.SILENT_STARTED, timezone.now())
        # WHEN / THEN
        assert is_sending(NotificationKind.NEST_ERASED) is expected
