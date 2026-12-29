from datetime import UTC
from datetime import datetime
from datetime import timedelta

import pytest

from marmotte.notifications.models import WriteCheck

START = datetime(2026, 11, 27, 14, 32, tzinfo=UTC)
"""When each test begins."""


@pytest.mark.django_db
class TestWriteCheck:
    def test_touch_keeps_a_single_row(self) -> None:
        """Each touch rewrites the only row."""
        # GIVEN
        WriteCheck.touch(START)
        # WHEN
        WriteCheck.touch(START + timedelta(minutes=1))
        # THEN
        assert list(WriteCheck.objects.values_list("written_at", flat=True)) == [START + timedelta(minutes=1)]
