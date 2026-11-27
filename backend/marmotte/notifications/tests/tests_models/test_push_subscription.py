import pytest
from django.utils import timezone

from marmotte.notifications.models import PushSubscription
from marmotte.phones.models import Phone


@pytest.mark.django_db
class TestPushSubscription:
    def test_subscription_is_valid_until_invalidated(self) -> None:
        """A subscription is valid from its creation until it is marked invalid."""
        # GIVEN
        phone = Phone.objects.create(name="iPhone")
        subscription = PushSubscription.objects.create(
            phone=phone, endpoint="https://web.push.apple.com/1", p256dh="client-key", auth="auth-secret"
        )
        valid_when_created = subscription.is_valid
        # WHEN
        subscription.invalid_at = timezone.now()
        subscription.invalid_reason = "HTTP 410"
        subscription.save()
        # THEN
        subscription.refresh_from_db()
        assert valid_when_created is True
        assert subscription.is_valid is False
