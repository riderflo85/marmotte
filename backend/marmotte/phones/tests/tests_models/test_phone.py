import pytest

from marmotte.phones.models import Phone


@pytest.mark.django_db
class TestPhone:
    def test_receives_alerts_by_default(self) -> None:
        """A new phone receives the alerts unless told otherwise."""
        # WHEN
        phone = Phone.objects.create(name="Phone")
        # THEN
        phone.refresh_from_db()
        assert phone.receives_alerts is True
