from django.http import HttpRequest
from django.utils import timezone
from ninja import Router

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Delivery
from marmotte.notifications.schemas import TestNotificationOut
from marmotte.notifications.utils.queue import enqueue

router = Router(tags=["notifications"])


# Not named test_*: pytest collects this module (test_*.py) and would run such a function as a test.
@router.post("/test", response=TestNotificationOut)
def queue_test_notification(request: HttpRequest) -> TestNotificationOut:
    """Queue a test notification for every recipient, to check that the phones receive it.

    Not authenticated yet: the device key of the paired phones arrives with lot 8.
    """
    notification = enqueue(NotificationKind.TEST, timezone.now())
    return TestNotificationOut(
        notification_id=notification.pk, recipients=Delivery.objects.filter(notification=notification).count()
    )
