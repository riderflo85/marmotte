from django.http import HttpRequest
from django.utils import timezone
from ninja import Router

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Delivery
from marmotte.notifications.schemas import TestNotificationOut
from marmotte.notifications.utils.queue import enqueue
from marmotte.phones.models import Phone

router = Router(tags=["notifications"])


# Not named test_*: pytest collects this module (test_*.py) and would run such a function as a test.
@router.post("/test", response=TestNotificationOut)
def queue_test_notification(request: HttpRequest) -> TestNotificationOut:
    """Queue a test notification for every phone with a valid subscription, recipient of the alerts or not.

    A tablet that skipped the alerts can still check that its notifications work. Not authenticated yet: the device key
    of the paired phones arrives with lot 8.
    """
    notification = enqueue(NotificationKind.TEST, timezone.now(), to=list(Phone.objects.order_by("id")))
    return TestNotificationOut(
        notification_id=notification.pk, recipients=Delivery.objects.filter(notification=notification).count()
    )
