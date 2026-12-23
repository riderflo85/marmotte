import pytest
from django.utils import timezone

from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.nest.utils.codes import hash_token
from marmotte.notifications.models import Delivery
from marmotte.notifications.tests.factories import make_phone
from marmotte.notifications.utils.queue import enqueue
from marmotte.notifications.utils.queue import recipients
from marmotte.phones.models import Phone
from marmotte.phones.utils.recipients import launch_refusal


@pytest.mark.django_db
class TestPhoneManagers:
    def test_a_removed_device_is_only_seen_by_all_objects(self) -> None:
        """A removed device no longer counts anywhere, but its deliveries can still be read."""
        # GIVEN
        phone = make_phone(key="device-key")
        enqueue(NotificationKind.TEST, timezone.now(), to=[phone])
        # WHEN
        Phone.objects.filter(pk=phone.pk).update(revoked_at=timezone.now())
        # THEN
        assert not Phone.objects.filter(pk=phone.pk).exists()
        assert recipients() == []
        assert launch_refusal() == RefusalCode.NO_RECIPIENT
        assert Phone.all_objects.get(pk=phone.pk).key_hash == hash_token("device-key")
        assert Delivery.objects.get().subscription.phone == phone
