import pytest
from django.test import Client

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import DeliveryStatus
from marmotte.notifications.models import Notification
from marmotte.notifications.tests.factories import make_phone


@pytest.mark.django_db
class TestTestNotificationView:
    def test_queues_a_test_notification(self, client: Client) -> None:
        """POST /api/notifications/test queues a test notification for each recipient."""
        # GIVEN
        make_phone("iPhone")
        make_phone("Pixel")
        # WHEN
        response = client.post("/api/notifications/test")
        # THEN
        notification = Notification.objects.get()
        assert response.status_code == 200
        assert response.json() == {"notification_id": str(notification.pk), "recipients": 2}
        assert notification.kind == NotificationKind.TEST
        deliveries = Delivery.objects.filter(notification=notification)
        assert deliveries.count() == 2
        assert set(deliveries.values_list("status", flat=True)) == {DeliveryStatus.PENDING}

    def test_without_recipient(self, client: Client) -> None:
        """Without any recipient, the test is still written, and it says that no phone will receive it."""
        # WHEN
        response = client.post("/api/notifications/test")
        # THEN
        notification = Notification.objects.get()
        assert response.status_code == 200
        assert response.json() == {"notification_id": str(notification.pk), "recipients": 0}
        assert not Delivery.objects.exists()
