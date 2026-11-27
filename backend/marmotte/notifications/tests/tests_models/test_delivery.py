from datetime import datetime
from datetime import timedelta

import pytest
from django.db import IntegrityError
from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.models import Urgency
from marmotte.phones.models import Phone


def _cry_and_subscription(now: datetime) -> tuple[Notification, PushSubscription]:
    """Write a phone with its subscription, and a cry alert queued at ``now``."""
    phone = Phone.objects.create(name="iPhone")
    subscription = PushSubscription.objects.create(
        phone=phone, endpoint="https://web.push.apple.com/1", p256dh="client-key", auth="auth-secret"
    )
    notification = Notification.objects.create(
        kind=NotificationKind.CRY,
        title="Bébé pleure",
        body="Entendu à 14:32",
        navigate_path="/live",
        urgency=Urgency.HIGH,
        ttl_s=600,
        event_at=now,
        created_at=now,
        deadline_at=now + timedelta(seconds=600),
    )
    return notification, subscription


@pytest.mark.django_db
class TestDelivery:
    def test_one_delivery_per_subscription_and_notification(self) -> None:
        """A notification is queued at most once for each subscription."""
        # GIVEN
        now = timezone.now()
        notification, subscription = _cry_and_subscription(now)
        Delivery.objects.create(notification=notification, subscription=subscription, next_attempt_at=now)
        # WHEN / THEN
        with pytest.raises(IntegrityError):
            Delivery.objects.create(notification=notification, subscription=subscription, next_attempt_at=now)

    def test_new_delivery_is_pending_and_unclaimed(self) -> None:
        """A new delivery waits in the queue: not claimed, not attempted, not sent."""
        # GIVEN
        now = timezone.now()
        notification, subscription = _cry_and_subscription(now)
        # WHEN
        delivery = Delivery.objects.create(notification=notification, subscription=subscription, next_attempt_at=now)
        # THEN
        delivery.refresh_from_db()
        assert delivery.status == DeliveryStatus.PENDING
        assert delivery.attempts == 0
        assert delivery.claimed_by == ""
        assert delivery.claimed_at is None
        assert delivery.sent_at is None
