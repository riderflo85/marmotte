from datetime import UTC
from datetime import datetime
from datetime import timedelta

import pytest

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.boot import BootReading
from marmotte.common.enums import MicStatus
from marmotte.common.enums import NotificationKind
from marmotte.modes.tests.factories import set_mode_state
from marmotte.modes.utils.actions import launch_sieste
from marmotte.nest.utils.seen import touch_seen
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import Notification
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone
from marmotte.phones.utils.absence import tell_absent_recipients

NOW = datetime(2026, 11, 30, 14, 32, 45, tzinfo=UTC)
"""The instant of the launch."""

WEEK = timedelta(days=7)
"""The longest silence that says nothing."""


def _silent(name: str, since: timedelta, *, receives_alerts: bool = True) -> Phone:
    """A device with a subscription, seen for the last time ``since`` before ``NOW``."""
    phone = make_phone(name, receives_alerts=receives_alerts)
    phone.last_seen_at = NOW - since
    phone.save(update_fields=["last_seen_at"])
    return phone


def _told() -> list[tuple[str, str]]:
    """The title of each absence message with the device it goes to, sorted."""
    deliveries = Delivery.objects.filter(notification__kind=NotificationKind.DEVICE_ABSENT)
    return sorted((d.notification.title, d.subscription.phone.name) for d in deliveries)


def _title(name: str) -> str:
    return f"{name} ne donne plus signe de vie"


def _absences() -> int:
    return Notification.objects.filter(kind=NotificationKind.DEVICE_ABSENT).count()


@pytest.mark.django_db
class TestTellAbsentRecipients:
    @pytest.mark.parametrize(
        ("since", "told"),
        [(WEEK, 0), (WEEK + timedelta(seconds=1), 1), (-timedelta(days=30), 0)],
        ids=["seven days", "seven days and a second", "seen in the future"],
    )
    def test_tells_after_more_than_seven_days(self, since: timedelta, told: int) -> None:
        """Only a silence longer than 7 days is told; a date ahead of a late clock is not one."""
        # GIVEN
        launcher = _silent("PC", timedelta(0))
        _silent("iPad", since)
        # WHEN
        tell_absent_recipients(NOW, launcher)
        # THEN
        assert _absences() == told

    def test_gives_the_whole_days_to_the_present_recipients(self) -> None:
        """The other recipients and the launcher are told once each, with the whole days of silence."""
        # GIVEN
        launcher = _silent("PC", timedelta(0))
        _silent("iPhone", timedelta(hours=2))
        _silent("iPad", timedelta(days=8, hours=23))
        # WHEN
        tell_absent_recipients(NOW, launcher)
        # THEN
        assert _told() == [(_title("iPad"), "PC"), (_title("iPad"), "iPhone")]
        assert Notification.objects.get().body == (
            "Marmotte n'y a pas été ouverte depuis 8 jours. Ouvre-la pour vérifier ses alertes."
        )

    def test_tells_one_absence_once_and_the_next_one_again(self) -> None:
        """A second launch says nothing; a device that came back and left again is told again."""
        # GIVEN
        launcher = _silent("PC", timedelta(0))
        absent = _silent("iPad", timedelta(days=8))
        tell_absent_recipients(NOW, launcher)
        # WHEN
        tell_absent_recipients(NOW + timedelta(days=1), launcher)
        first_absence = _absences()
        back = NOW + timedelta(days=2)
        touch_seen(Phone.objects.get(pk=absent.pk), back)
        touch_seen(launcher, back + timedelta(days=8))
        tell_absent_recipients(back + timedelta(days=8), launcher)
        # THEN
        assert first_absence == 1
        assert _absences() == 2

    def test_two_absent_devices_are_not_told_of_each_other(self) -> None:
        """Each absence has its message, sent to no silent device, not even one already told."""
        # GIVEN
        launcher = _silent("PC", timedelta(0))
        _silent("iPad", timedelta(days=8))
        _silent("iPhone", timedelta(days=9))
        told_before = _silent("Tablet", timedelta(days=10))
        told_before.absence_notified_at = NOW - timedelta(days=2)
        told_before.save(update_fields=["absence_notified_at"])
        # WHEN
        tell_absent_recipients(NOW, launcher)
        # THEN
        assert _told() == [(_title("iPad"), "PC"), (_title("iPhone"), "PC")]

    def test_a_launcher_that_is_not_a_recipient_is_told(self) -> None:
        """With a single recipient, absent, the subscribed PC that launches receives the message."""
        # GIVEN
        launcher = _silent("PC", timedelta(0), receives_alerts=False)
        _silent("iPad", timedelta(days=8))
        # WHEN
        tell_absent_recipients(NOW, launcher)
        # THEN
        assert _told() == [(_title("iPad"), "PC")]

    def test_nobody_to_tell_leaves_the_absence_for_the_next_launch(self) -> None:
        """A launcher without subscription and no present recipient: nothing is queued nor noted."""
        # GIVEN
        launcher = Phone.objects.create(name="PC")
        absent = _silent("iPad", timedelta(days=8))
        # WHEN
        tell_absent_recipients(NOW, launcher)
        # THEN
        assert _absences() == 0
        assert Phone.objects.get(pk=absent.pk).absence_notified_at is None

    def test_with_no_one_else_the_silent_devices_are_told_of_each_other(self) -> None:
        """A launcher without subscription and only silent recipients: each is told of the other, once."""
        # GIVEN
        launcher = Phone.objects.create(name="PC")
        _silent("iPad", timedelta(days=8))
        _silent("iPhone", timedelta(days=9))
        # WHEN
        tell_absent_recipients(NOW, launcher)
        tell_absent_recipients(NOW + timedelta(days=1), launcher)
        # THEN
        assert _told() == [(_title("iPad"), "iPhone"), (_title("iPhone"), "iPad")]
        assert _absences() == 2

    def test_the_launcher_is_never_told_as_silent(self) -> None:
        """A launching device whose sign of life was not written is neither announced nor noted."""
        # GIVEN
        launcher = _silent("PC", timedelta(days=8))
        # WHEN
        tell_absent_recipients(NOW, launcher)
        # THEN
        assert _absences() == 0
        assert Phone.objects.get(pk=launcher.pk).absence_notified_at is None

    def test_a_refused_launch_writes_nothing(self) -> None:
        """A launch refused for the micro tells no absence and notes none."""
        # GIVEN
        set_mode_state()
        launcher = _silent("PC", timedelta(0))
        absent = _silent("iPad", timedelta(days=8))
        # WHEN / THEN
        with pytest.raises(ActionRefused):
            launch_sieste(BootReading("b", 10.0), MicStatus.SILENT, now=NOW, launched_by=launcher)
        assert Notification.objects.count() == 0
        assert Phone.objects.get(pk=absent.pk).absence_notified_at is None
