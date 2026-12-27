import logging
from datetime import UTC
from datetime import datetime
from datetime import timedelta

import pytest
from django.utils import timezone

from marmotte.base.tests.log_lines import log_lines
from marmotte.base.utils.errors import ActionRefused
from marmotte.common.boot import BootReading
from marmotte.common.enums import MicStatus
from marmotte.common.enums import Mode
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import RefusalCode
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.modes.tests.factories import queued_kinds
from marmotte.modes.tests.factories import set_mode_state
from marmotte.modes.utils import actions
from marmotte.modes.utils.actions import end_service
from marmotte.modes.utils.actions import enter_maintenance
from marmotte.modes.utils.actions import launch_sieste
from marmotte.modes.utils.actions import launch_silent
from marmotte.modes.utils.actions import leave_maintenance
from marmotte.modes.utils.actions import start_boot
from marmotte.modes.utils.machine import effective_mode
from marmotte.notifications.models import Notification
from marmotte.notifications.models import PushSubscription
from marmotte.notifications.tests.factories import make_phone
from marmotte.phones.models import Phone
from marmotte.preferences.models import Preferences

NOW = datetime(2026, 11, 30, 14, 32, 45, tzinfo=UTC)
"""The instant given to the actions; 30 s later is in the next minute, so a text written from it shows the minute."""

BOOT = BootReading("b", 10.0)
"""The boot the tests run in, 10 s after the Pi was switched on, whose start-up the web service has done."""

LOGGER = "marmotte.modes"
"""The logger the actions write to, and the ones below it."""

RUNNING_ENDS_AT_S = {"countdown": 40.0, "sieste": 5.0}
"""End of the countdown that puts the Sieste in ``countdown`` or in ``sieste`` at the uptime of ``BOOT``."""


@pytest.fixture(autouse=True)
def recipient() -> Phone:
    """A phone that receives the alerts and has a valid subscription: the babyphone can be launched by default."""
    return make_phone("iPhone")


def _assert_nothing_changed(before: ModeState) -> None:
    """Check that a refused action wrote nothing: the row is as it was and no notification was queued."""
    after = ModeState.load()
    assert after.snapshot() == before.snapshot()
    assert after.mic_failure_notified == before.mic_failure_notified
    assert Notification.objects.count() == 0


@pytest.mark.django_db
class TestLaunchSieste:
    def test_starts_countdown_from_preferences(self) -> None:
        """The countdown has the length of the setting, ends that long after the boot clock now, and is announced."""
        # GIVEN
        set_mode_state(countdown_s=99)
        Preferences.objects.update(countdown_s=30)
        # WHEN
        state = launch_sieste(BOOT, MicStatus.OK, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.service == Service.SIESTE
        assert saved.boot_id == "b"
        assert saved.countdown_s == 30
        assert saved.countdown_ends_at_s == 40.0
        assert state.pk == saved.pk
        assert state.countdown_ends_at_s == 40.0
        assert effective_mode(saved.snapshot(), BOOT) == Mode.COUNTDOWN
        assert queued_kinds() == [NotificationKind.SIESTE_STARTED]
        notification = Notification.objects.get()
        assert notification.event_at == NOW + timedelta(seconds=30)
        end_time = timezone.localtime(NOW + timedelta(seconds=30)).strftime("%H:%M")
        assert notification.body == f"Alertes actives à {end_time}"

    def test_logs_the_launch(self, caplog: pytest.LogCaptureFixture) -> None:
        """A launch writes one INFO line with the length and the end of the countdown (uptime)."""
        # GIVEN
        set_mode_state()
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            launch_sieste(BOOT, MicStatus.OK, countdown_s=45, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, "Sieste launched: countdown_s=45 ends_at_s=55.0")]

    def test_refusal_logs_nothing(self, caplog: pytest.LogCaptureFixture) -> None:
        """A refused launch is an expected answer, not an event: nothing is logged."""
        # GIVEN
        set_mode_state()
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER), pytest.raises(ActionRefused):
            launch_sieste(BOOT, MicStatus.SILENT, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == []

    def test_uses_a_changed_preference(self) -> None:
        """The length comes from the setting as it is now, not from the one of the last launch."""
        # GIVEN
        set_mode_state()
        Preferences.objects.update(countdown_s=60)
        # WHEN
        launch_sieste(BOOT, MicStatus.OK, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.countdown_s == 60
        assert saved.countdown_ends_at_s == 70.0
        assert Notification.objects.get().event_at == NOW + timedelta(seconds=60)

    def test_countdown_given_at_launch(self) -> None:
        """A countdown given with the launch wins over the setting, which stays as it is."""
        # GIVEN
        set_mode_state()
        # WHEN
        launch_sieste(BOOT, MicStatus.OK, countdown_s=45, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.countdown_s == 45
        assert saved.countdown_ends_at_s == 55.0
        assert Notification.objects.get().event_at == NOW + timedelta(seconds=45)
        assert Preferences.load().countdown_s == 30

    def test_without_now_uses_the_clock(self) -> None:
        """Without ``now``, the notification is queued at the time of the day."""
        # GIVEN
        set_mode_state()
        before = timezone.now()
        # WHEN
        launch_sieste(BOOT, MicStatus.OK)
        # THEN
        notification = Notification.objects.get()
        assert before <= notification.created_at <= timezone.now()
        assert notification.event_at == notification.created_at + timedelta(seconds=30)

    @pytest.mark.parametrize("mic", [MicStatus.SILENT, MicStatus.TEST_FAILED, MicStatus.UNKNOWN])
    def test_refused_when_mic_not_ok(self, mic: MicStatus) -> None:
        """The Sieste cannot be launched while the micro is not working (F-44): nothing is written or queued."""
        # GIVEN
        before = set_mode_state()
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            launch_sieste(BOOT, mic, now=NOW)
        assert refusal.value.code is RefusalCode.MIC_NOT_OK
        _assert_nothing_changed(before)

    def test_refused_on_the_setup_wifi(self) -> None:
        """No alert would leave the setup Wi-Fi: the Sieste is refused, before the micro is looked at."""
        # GIVEN
        before = set_mode_state()
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            launch_sieste(BOOT, MicStatus.SILENT, setup_open=True, now=NOW)
        assert refusal.value.code is RefusalCode.SETUP_NETWORK
        _assert_nothing_changed(before)

    def test_refused_without_recipient(self) -> None:
        """Without a phone that receives the alerts, the Sieste is refused."""
        # GIVEN
        Phone.objects.update(receives_alerts=False)
        before = set_mode_state()
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            launch_sieste(BOOT, MicStatus.OK, now=NOW)
        assert refusal.value.code is RefusalCode.NO_RECIPIENT
        _assert_nothing_changed(before)

    def test_refused_without_valid_recipient(self, recipient: Phone) -> None:
        """A recipient whose subscription is invalid does not count: the parents must open the app on it again."""
        # GIVEN
        PushSubscription.objects.filter(phone=recipient).update(invalid_at=timezone.now(), invalid_reason="HTTP 410")
        before = set_mode_state()
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            launch_sieste(BOOT, MicStatus.OK, now=NOW)
        assert refusal.value.code is RefusalCode.NO_VALID_RECIPIENT
        _assert_nothing_changed(before)

    @pytest.mark.parametrize("ends_at_s", RUNNING_ENDS_AT_S.values(), ids=RUNNING_ENDS_AT_S.keys())
    def test_refused_when_already_running(self, ends_at_s: float) -> None:
        """A Sieste in its countdown or in progress cannot be launched again."""
        # GIVEN
        before = set_mode_state(Service.SIESTE, countdown_ends_at_s=ends_at_s)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            launch_sieste(BOOT, MicStatus.OK, now=NOW)
        assert refusal.value.code is RefusalCode.ALREADY_RUNNING
        _assert_nothing_changed(before)

    def test_refused_in_maintenance(self) -> None:
        """Nothing is launched while an update is running."""
        # GIVEN
        before = set_mode_state(maintenance=True)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            launch_sieste(BOOT, MicStatus.OK, now=NOW)
        assert refusal.value.code is RefusalCode.MAINTENANCE
        _assert_nothing_changed(before)

    @pytest.mark.parametrize(
        ("maintenance", "service", "ends_at_s", "expected"),
        [
            (True, Service.SIESTE, 40.0, RefusalCode.MAINTENANCE),
            (False, Service.SIESTE, 40.0, RefusalCode.ALREADY_RUNNING),
            (False, Service.NONE, None, RefusalCode.MIC_NOT_OK),
        ],
        ids=["maintenance_before_running", "running_before_micro", "micro_before_recipient"],
    )
    def test_refusals_come_in_order(
        self, maintenance: bool, service: Service, ends_at_s: float | None, expected: RefusalCode
    ) -> None:
        """With several reasons to refuse, the first of the list is given: maintenance, running, micro, recipient."""
        # GIVEN
        # Every reason that is not before the expected one holds too: the micro is silent and no phone is a recipient.
        set_mode_state(service, countdown_ends_at_s=ends_at_s, maintenance=maintenance)
        Phone.objects.update(receives_alerts=False)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            launch_sieste(BOOT, MicStatus.SILENT, now=NOW)
        assert refusal.value.code is expected

    def test_from_silent(self) -> None:
        """The Sieste can be launched from the silent watch; the countdown starts."""
        # GIVEN
        set_mode_state(Service.SILENT)
        # WHEN
        launch_sieste(BOOT, MicStatus.OK, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.service == Service.SIESTE
        assert effective_mode(saved.snapshot(), BOOT) == Mode.COUNTDOWN
        assert queued_kinds() == [NotificationKind.SIESTE_STARTED]

    def test_launch_during_start_up_resets_the_micro_flag(self) -> None:
        """Launching before the web did the start-up does it: the micro flag of the old boot is cleared."""
        # GIVEN
        set_mode_state(boot_id="old", mic_failure_notified=True)
        # WHEN
        launch_sieste(BOOT, MicStatus.OK, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.boot_id == "b"
        assert saved.mic_failure_notified is False

    def test_launch_in_the_same_boot_keeps_the_micro_flag(self) -> None:
        """Within a boot whose start-up is done, a launch leaves the micro flag alone."""
        # GIVEN
        set_mode_state(boot_id="b", mic_failure_notified=True)
        # WHEN
        launch_sieste(BOOT, MicStatus.OK, now=NOW)
        # THEN
        assert ModeState.load().mic_failure_notified is True

    def test_failed_queue_leaves_the_state_unchanged(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """If the notification cannot be queued, the mode is not written either: both are one transaction."""
        # GIVEN
        before = set_mode_state()

        def broken(*args: object, **kwargs: object) -> Notification:
            raise RuntimeError("the queue is broken")

        monkeypatch.setattr(actions, "enqueue", broken)
        # WHEN / THEN
        with pytest.raises(RuntimeError):
            launch_sieste(BOOT, MicStatus.OK, now=NOW)
        _assert_nothing_changed(before)


@pytest.mark.django_db
class TestLaunchSilent:
    def test_from_setup(self) -> None:
        """The silent watch starts at once, with no countdown, and is announced."""
        # GIVEN
        set_mode_state()
        # WHEN
        state = launch_silent(BOOT, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.service == Service.SILENT
        assert saved.boot_id == "b"
        assert saved.countdown_ends_at_s is None
        assert state.pk == saved.pk
        assert effective_mode(saved.snapshot(), BOOT) == Mode.SILENT
        assert queued_kinds() == [NotificationKind.SILENT_STARTED]
        assert Notification.objects.get().event_at == NOW

    def test_logs_the_launch(self, caplog: pytest.LogCaptureFixture) -> None:
        """A launch writes one INFO line."""
        # GIVEN
        set_mode_state()
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            launch_silent(BOOT, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, "Silent watch launched")]

    def test_refusal_logs_nothing(self, caplog: pytest.LogCaptureFixture) -> None:
        """A refused launch is an expected answer, not an event: nothing is logged."""
        # GIVEN
        set_mode_state(Service.SILENT)
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER), pytest.raises(ActionRefused):
            launch_silent(BOOT, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == []

    def test_from_sieste(self) -> None:
        """The silent watch replaces a Sieste in its countdown, and the end of the countdown is cleared."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=40.0)
        # WHEN
        launch_silent(BOOT, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.service == Service.SILENT
        assert saved.countdown_ends_at_s is None
        assert queued_kinds() == [NotificationKind.SILENT_STARTED]

    def test_with_failed_micro(self) -> None:
        """A failed micro does not prevent the silent watch: only « Surveillance silencieuse » is queued here."""
        # GIVEN
        set_mode_state()
        ModeState.objects.update(mic_test_failed=True)
        # WHEN
        launch_silent(BOOT, now=NOW)
        # THEN
        # « Micro en panne » comes from the loop of the web, which sees the micro; the action does not know it.
        assert ModeState.load().service == Service.SILENT
        assert queued_kinds() == [NotificationKind.SILENT_STARTED]

    def test_refused_without_recipient(self) -> None:
        """Without a phone that receives the alerts, the silent watch is refused."""
        # GIVEN
        Phone.objects.update(receives_alerts=False)
        before = set_mode_state()
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            launch_silent(BOOT, now=NOW)
        assert refusal.value.code is RefusalCode.NO_RECIPIENT
        _assert_nothing_changed(before)

    def test_refused_without_valid_recipient(self, recipient: Phone) -> None:
        """A recipient whose subscription is invalid does not count for the silent watch either."""
        # GIVEN
        PushSubscription.objects.filter(phone=recipient).update(invalid_at=timezone.now(), invalid_reason="HTTP 410")
        before = set_mode_state()
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            launch_silent(BOOT, now=NOW)
        assert refusal.value.code is RefusalCode.NO_VALID_RECIPIENT
        _assert_nothing_changed(before)

    def test_refused_when_already_running(self) -> None:
        """The silent watch cannot be launched again."""
        # GIVEN
        before = set_mode_state(Service.SILENT)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            launch_silent(BOOT, now=NOW)
        assert refusal.value.code is RefusalCode.ALREADY_RUNNING
        _assert_nothing_changed(before)

    def test_refused_in_maintenance(self) -> None:
        """Nothing is launched while an update is running."""
        # GIVEN
        before = set_mode_state(maintenance=True)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            launch_silent(BOOT, now=NOW)
        assert refusal.value.code is RefusalCode.MAINTENANCE
        _assert_nothing_changed(before)

    def test_launch_during_start_up_resets_the_micro_flag(self) -> None:
        """Launching before the web did the start-up does it: the micro flag of the old boot is cleared."""
        # GIVEN
        set_mode_state(boot_id="old", mic_failure_notified=True)
        # WHEN
        launch_silent(BOOT, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.boot_id == "b"
        assert saved.mic_failure_notified is False

    def test_launch_in_the_same_boot_keeps_the_micro_flag(self) -> None:
        """Within a boot whose start-up is done, a launch leaves the micro flag alone."""
        # GIVEN
        set_mode_state(boot_id="b", mic_failure_notified=True)
        # WHEN
        launch_silent(BOOT, now=NOW)
        # THEN
        assert ModeState.load().mic_failure_notified is True


@pytest.mark.django_db
class TestEndService:
    def test_ends_sieste(self) -> None:
        """Ending a Sieste goes back to the setup, clears the countdown and announces it."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=5.0)
        # WHEN
        state = end_service(BOOT, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.service == Service.NONE
        assert saved.countdown_ends_at_s is None
        assert state.pk == saved.pk
        assert effective_mode(saved.snapshot(), BOOT) == Mode.SETUP
        assert queued_kinds() == [NotificationKind.SIESTE_ENDED]
        assert Notification.objects.get().event_at == NOW

    @pytest.mark.parametrize("service", [Service.SIESTE, Service.SILENT])
    def test_logs_which_service_ended(self, service: Service, caplog: pytest.LogCaptureFixture) -> None:
        """Ending a service writes one INFO line that says which one ended."""
        # GIVEN
        set_mode_state(service, countdown_ends_at_s=RUNNING_ENDS_AT_S["sieste"] if service == Service.SIESTE else None)
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            end_service(BOOT, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, f"Service ended: service={service.value}")]

    def test_refusal_logs_nothing(self, caplog: pytest.LogCaptureFixture) -> None:
        """Nothing was launched: the refusal is an expected answer, not an event, and nothing is logged."""
        # GIVEN
        set_mode_state()
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER), pytest.raises(ActionRefused):
            end_service(BOOT, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == []

    def test_ends_countdown(self) -> None:
        """A Sieste can be ended during its countdown, and it is still « Sieste terminée »."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=40.0)
        # WHEN
        end_service(BOOT, now=NOW)
        # THEN
        assert ModeState.load().service == Service.NONE
        assert queued_kinds() == [NotificationKind.SIESTE_ENDED]

    def test_ends_silent(self) -> None:
        """Ending the silent watch goes back to the setup and says « Surveillance terminée »."""
        # GIVEN
        set_mode_state(Service.SILENT)
        # WHEN
        end_service(BOOT, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.service == Service.NONE
        assert effective_mode(saved.snapshot(), BOOT) == Mode.SETUP
        assert queued_kinds() == [NotificationKind.SILENT_ENDED]

    def test_refused_in_setup(self) -> None:
        """Nothing is ended when nothing is in service."""
        # GIVEN
        before = set_mode_state()
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            end_service(BOOT, now=NOW)
        assert refusal.value.code is RefusalCode.NOT_IN_SERVICE
        _assert_nothing_changed(before)

    def test_refused_in_maintenance(self) -> None:
        """Nothing is ended while an update is running."""
        # GIVEN
        before = set_mode_state(Service.SILENT, maintenance=True)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            end_service(BOOT, now=NOW)
        assert refusal.value.code is RefusalCode.MAINTENANCE
        _assert_nothing_changed(before)

    def test_end_during_start_up_does_the_start_up(self) -> None:
        """Ending a resumed Sieste before the web did the start-up does it: setup at once, flag cleared."""
        # GIVEN
        set_mode_state(Service.SIESTE, boot_id="old", countdown_ends_at_s=500.0, mic_failure_notified=True)
        assert effective_mode(ModeState.load().snapshot(), BOOT) == Mode.STARTING
        # WHEN
        end_service(BOOT, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.service == Service.NONE
        assert saved.boot_id == "b"
        assert saved.mic_failure_notified is False
        assert effective_mode(saved.snapshot(), BOOT) == Mode.SETUP
        assert queued_kinds() == [NotificationKind.SIESTE_ENDED]
        # WHEN
        start_boot(BOOT, MicStatus.SILENT, now=NOW)
        # THEN
        assert ModeState.load().snapshot() == saved.snapshot()
        assert queued_kinds() == [NotificationKind.SIESTE_ENDED]

    def test_end_in_the_same_boot_keeps_the_micro_flag(self) -> None:
        """Within a boot whose start-up is done, ending leaves the micro flag alone."""
        # GIVEN
        set_mode_state(Service.SILENT, boot_id="b", mic_failure_notified=True)
        # WHEN
        end_service(BOOT, now=NOW)
        # THEN
        assert ModeState.load().mic_failure_notified is True


@pytest.mark.django_db
class TestMaintenance:
    @pytest.mark.parametrize("ends_at_s", RUNNING_ENDS_AT_S.values(), ids=RUNNING_ENDS_AT_S.keys())
    def test_refused_in_sieste(self, ends_at_s: float) -> None:
        """An update cannot start during a Sieste, nor during its countdown (F-53)."""
        # GIVEN
        before = set_mode_state(Service.SIESTE, countdown_ends_at_s=ends_at_s)
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            enter_maintenance(BOOT)
        assert refusal.value.code is RefusalCode.SIESTE_RUNNING
        _assert_nothing_changed(before)

    def test_refused_while_a_sieste_awaits_its_resumption(self) -> None:
        """A Sieste kept across a reboot is in service even before the start-up: the update is refused all the same."""
        # GIVEN
        # The web has not done the start-up of this boot yet: the mode is ``starting``, the Sieste is only waiting.
        before = set_mode_state(Service.SIESTE, boot_id="old", countdown_ends_at_s=5000.0)
        assert effective_mode(before.snapshot(), BOOT) == Mode.STARTING
        # WHEN / THEN
        with pytest.raises(ActionRefused) as refusal:
            enter_maintenance(BOOT)
        assert refusal.value.code is RefusalCode.SIESTE_RUNNING
        _assert_nothing_changed(before)

    def test_from_silent_then_leave(self) -> None:
        """An update can start during the silent watch, then ends; the service is kept and nothing is queued."""
        # GIVEN
        set_mode_state(Service.SILENT)
        # WHEN
        entered = enter_maintenance(BOOT)
        # THEN
        assert entered.maintenance is True
        assert ModeState.load().maintenance is True
        assert effective_mode(ModeState.load().snapshot(), BOOT) == Mode.MAINTENANCE
        # WHEN
        left = leave_maintenance()
        # THEN
        assert left.maintenance is False
        saved = ModeState.load()
        assert saved.maintenance is False
        assert saved.service == Service.SILENT
        assert effective_mode(saved.snapshot(), BOOT) == Mode.SILENT
        assert Notification.objects.count() == 0

    def test_logs_entering_and_leaving(self, caplog: pytest.LogCaptureFixture) -> None:
        """Entering the maintenance and leaving it each write one INFO line."""
        # GIVEN
        set_mode_state()
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            enter_maintenance(BOOT)
            leave_maintenance()
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, "Maintenance entered"), (logging.INFO, "Maintenance left")]

    def test_refused_entry_logs_nothing(self, caplog: pytest.LogCaptureFixture) -> None:
        """An update refused during a Sieste is an expected answer, not an event: nothing is logged."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=RUNNING_ENDS_AT_S["sieste"])
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER), pytest.raises(ActionRefused):
            enter_maintenance(BOOT)
        # THEN
        assert log_lines(caplog, LOGGER) == []

    def test_from_setup(self) -> None:
        """An update can start when nothing is in service."""
        # GIVEN
        set_mode_state()
        # WHEN
        enter_maintenance(BOOT)
        # THEN
        assert effective_mode(ModeState.load().snapshot(), BOOT) == Mode.MAINTENANCE
