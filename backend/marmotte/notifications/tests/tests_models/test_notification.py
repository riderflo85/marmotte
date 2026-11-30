import pytest
from django.db import IntegrityError
from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.notifications.models import Notification
from marmotte.notifications.models import Urgency


@pytest.mark.django_db
class TestNotification:
    def test_ttl_is_never_zero(self) -> None:
        """The database refuses a notification that the push service could drop at once (TTL of 0)."""
        # GIVEN
        now = timezone.now()
        # WHEN / THEN
        with pytest.raises(IntegrityError):
            Notification.objects.create(
                kind=NotificationKind.TEST,
                title="Notification de test",
                body="Envoyée à 14:32",
                navigate_path="/push-test/",
                urgency=Urgency.NORMAL,
                ttl_s=0,
                event_at=now,
                created_at=now,
                deadline_at=now,
            )
