import logging
from pathlib import Path

import pytest
from django.utils import timezone
from pytest_django import Settings

from marmotte.base.utils.errors import ActionRefused
from marmotte.common.boot import BootReading
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.modes.tests.factories import queued_kinds
from marmotte.modes.tests.factories import set_mode_state
from marmotte.nest.models import Invitation
from marmotte.nest.models import Nest
from marmotte.nest.models import Person
from marmotte.nest.utils import reset
from marmotte.nest.utils.label import create_label_code
from marmotte.nest.utils.pairing import create_invitation
from marmotte.nest.utils.pairing import create_nest
from marmotte.nest.utils.reset import reset_nest
from marmotte.notifications.models import Delivery
from marmotte.notifications.models import Notification
from marmotte.notifications.tests.factories import make_person
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone
from marmotte.preferences.models import Preferences

BOOT = BootReading(boot_id="b", uptime_s=1000.0)


def _nest() -> list[Phone]:
    """A nest of three devices (two of the super admin) with an invitation."""
    Nest.objects.create(name="Test burrow", security_code_hash="hash")
    admin = make_person("Parent A", is_admin=True)
    phones = [
        make_phone("Admin phone", person=admin, key="key-1"),
        make_phone("Admin tablet", person=admin, receives_alerts=False, key="key-2"),
        make_phone("Member phone", person=make_person("Parent B"), key="key-3"),
    ]
    create_invitation(phones[0], person_id=None, person_name="Parent C", replaces_id=None)
    return phones


def _assert_erased(phones: list[Phone]) -> None:
    assert not Nest.objects.exists()
    assert not Person.objects.exists()
    assert not Invitation.objects.exists()
    assert not Phone.objects.exists()
    rows = Phone.all_objects.filter(pk__in=[phone.pk for phone in phones])
    assert [(row.key_hash, row.person, row.receives_alerts) for row in rows] == [(None, None, False)] * len(phones)


@pytest.mark.django_db
class TestResetNest:
    @pytest.mark.parametrize(
        ("service", "countdown_ends_at_s", "ended"),
        [
            (Service.SIESTE, 500.0, [NotificationKind.SIESTE_ENDED]),
            (Service.SIESTE, 2000.0, [NotificationKind.SIESTE_ENDED]),
            (Service.SILENT, None, [NotificationKind.SILENT_ENDED]),
            (Service.NONE, None, []),
        ],
    )
    def test_erases_the_nest(
        self, service: Service, countdown_ends_at_s: float | None, ended: list[NotificationKind]
    ) -> None:
        """The service ends as usual, each device gets the goodbye, and nothing of the nest is left."""
        # GIVEN
        phones = _nest()
        set_mode_state(service, countdown_ends_at_s=countdown_ends_at_s)
        # WHEN
        ids = reset_nest(BOOT)
        # THEN
        assert sorted(ids) == sorted(phone.pk for phone in phones)
        _assert_erased(phones)
        assert ModeState.load().service == Service.NONE.value
        assert queued_kinds() == sorted([*ended, *[NotificationKind.NEST_ERASED] * 3])
        goodbyes = Delivery.objects.filter(notification__kind=NotificationKind.NEST_ERASED)
        assert sorted(goodbyes.values_list("subscription__phone_id", flat=True)) == sorted(ids)
        if ended:
            # Told to the two recipients of before the wipe.
            assert Delivery.objects.filter(notification__kind=ended[0]).count() == 2

    def test_maintenance_changes_nothing(self) -> None:
        """During an update the wipe is refused: nothing in the database moves."""
        # GIVEN
        phones = _nest()
        set_mode_state(Service.SIESTE, maintenance=True)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            reset_nest(BOOT)
        assert refusal.value.code == RefusalCode.MAINTENANCE
        assert Nest.objects.exists()
        assert Phone.objects.count() == len(phones)
        assert ModeState.load().service == Service.SIESTE.value
        assert not Notification.objects.exists()

    def test_maintenance_without_a_nest_is_refused(self) -> None:
        """The maintenance is checked first: the button, which also wipes the networks, does nothing during one."""
        # GIVEN
        set_mode_state(maintenance=True)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            reset_nest(BOOT)
        assert refusal.value.code == RefusalCode.MAINTENANCE

    def test_without_a_nest_does_nothing(self) -> None:
        """With no nest there is nothing to erase, and the service and the devices are left as they are."""
        # GIVEN
        phone = make_phone()
        set_mode_state(Service.SILENT)
        # WHEN
        ids = reset_nest(BOOT)
        # THEN
        assert ids == []
        assert Phone.objects.filter(pk=phone.pk).exists()
        assert ModeState.load().service == Service.SILENT.value
        assert not Notification.objects.exists()

    def test_a_failure_halfway_leaves_the_nest_whole(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A wipe that fails after the first device has gone rolls everything back."""
        # GIVEN
        phones = _nest()
        set_mode_state(Service.SIESTE)
        revoked: list[Phone] = []
        real = reset.revoke_phone

        def failing(phone: Phone, *args: object, **kwargs: object) -> None:
            if revoked:
                raise RuntimeError("disk full")
            revoked.append(phone)
            real(phone, timezone.now(), notify=NotificationKind.NEST_ERASED)

        monkeypatch.setattr(reset, "revoke_phone", failing)
        # WHEN / THEN
        with pytest.raises(RuntimeError):
            reset_nest(BOOT)
        assert revoked
        assert Nest.objects.exists()
        assert Person.objects.count() == 2
        assert Invitation.objects.exists()
        assert Phone.objects.count() == len(phones)
        assert ModeState.load().service == Service.SIESTE.value
        assert not Notification.objects.exists()

    def test_keeps_the_settings_and_the_label_code(self, settings: Settings, tmp_path: Path) -> None:
        """The settings and the label survive, and the code of the label creates a nest again."""
        # GIVEN
        settings.DATA_DIR = tmp_path
        label_code = create_label_code()
        _nest()
        Preferences.objects.update_or_create(pk=Preferences.load().pk, defaults={"countdown_s": 77})
        files = sorted(path.name for path in tmp_path.iterdir())
        # WHEN
        reset_nest(BOOT)
        phone, _ = create_nest(label_code, "Test burrow", "test-security-code", "Parent A", "New device")
        # THEN
        assert Preferences.load().countdown_s == 77
        assert set(files) <= {path.name for path in tmp_path.iterdir()}
        assert list(Phone.objects.all()) == [phone]

    def test_logs_the_wipe_without_names_or_keys(self, caplog: pytest.LogCaptureFixture) -> None:
        """The wipe is written in the log with the number of devices, and nothing that identifies anyone."""
        # GIVEN
        _nest()
        set_mode_state()
        caplog.set_level(logging.INFO)
        # WHEN
        reset_nest(BOOT)
        # THEN
        assert "Nest erased: 3 devices removed" in caplog.text
        for secret in ("Parent", "Admin", "Member", "Test burrow", "key-", "hash"):
            assert secret not in caplog.text
