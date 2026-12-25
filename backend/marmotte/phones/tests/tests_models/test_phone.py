import pytest

from marmotte.phones.models import Phone


@pytest.mark.django_db
class TestPhone:
    def test_does_not_receive_alerts_by_default(self) -> None:
        """A new device has no subscription yet: it is not a recipient."""
        # WHEN
        phone = Phone.objects.create(name="Phone")
        # THEN
        phone.refresh_from_db()
        assert phone.receives_alerts is False
