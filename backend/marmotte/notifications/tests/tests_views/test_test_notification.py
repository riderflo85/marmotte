import pytest
from django.test import Client
from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone


@pytest.mark.django_db
class TestTestNotificationView:
    def test_queues_a_test_notification(self, phone_client: Client) -> None:
        """POST /api/notifications/test queues a test notification for each phone with a valid subscription."""
        # GIVEN
        make_phone("iPhone")
        make_phone("Pixel")
        # WHEN
        response = phone_client.post("/api/notifications/test")
        # THEN
        notification = Notification.objects.get()
        assert response.status_code == 200
        assert response.json() == {"notification_id": str(notification.pk), "recipients": 2}
        assert notification.kind == NotificationKind.TEST
        deliveries = Delivery.objects.filter(notification=notification)
        assert deliveries.count() == 2
        assert set(deliveries.values_list("status", flat=True)) == {DeliveryStatus.PENDING}

    def test_without_subscribed_phone(self, phone_client: Client) -> None:
        """Without any subscribed phone, the test is still written, and it says that no phone will receive it."""
        # WHEN
        response = phone_client.post("/api/notifications/test")
        # THEN
        notification = Notification.objects.get()
        assert response.status_code == 200
        assert response.json() == {"notification_id": str(notification.pk), "recipients": 0}
        assert not Delivery.objects.exists()

    def test_test_notification_reaches_phones_that_do_not_receive_alerts(self, phone_client: Client) -> None:
        """A phone that skips the alerts, with a valid subscription, still gets the test, like a recipient."""
        # GIVEN
        recipient = make_phone("iPhone")
        tablet = make_phone("iPad", receives_alerts=False)
        # WHEN
        response = phone_client.post("/api/notifications/test")
        # THEN
        notification = Notification.objects.get()
        assert response.status_code == 200
        assert response.json() == {"notification_id": str(notification.pk), "recipients": 2}
        deliveries = Delivery.objects.filter(notification=notification).order_by("subscription__phone_id")
        assert list(deliveries.values_list("subscription__phone_id", flat=True)) == [recipient.pk, tablet.pk]

    def test_test_notification_skips_invalid_subscriptions(self, phone_client: Client) -> None:
        """A phone whose subscription was refused by the push service gets no test, and is not counted."""
        # GIVEN
        invalidated = make_phone("iPhone")
        valid = make_phone("iPad", receives_alerts=False)
        PushSubscription.objects.filter(phone=invalidated).update(invalid_at=timezone.now(), invalid_reason="HTTP 410")
        # WHEN
        response = phone_client.post("/api/notifications/test")
        # THEN
        notification = Notification.objects.get()
        assert response.status_code == 200
        assert response.json() == {"notification_id": str(notification.pk), "recipients": 1}
        deliveries = Delivery.objects.filter(notification=notification)
        assert list(deliveries.values_list("subscription__phone_id", flat=True)) == [valid.pk]
