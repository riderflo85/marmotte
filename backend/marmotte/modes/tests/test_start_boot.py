import logging
from datetime import UTC
from datetime import datetime
from datetime import timedelta

import pytest
from django.utils import timezone

from marmotte.base.tests.log_lines import log_lines
from marmotte.common.boot import BootReading
from marmotte.common.enums import MicStatus
from marmotte.common.enums import Mode
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.modes.tests.factories import queued_kinds
from marmotte.modes.tests.factories import set_mode_state
from marmotte.modes.utils.actions import start_boot
from marmotte.modes.utils.machine import effective_mode
from marmotte.notifications.models import Notification
from marmotte.notifications.tests.factories import make_phone
from marmotte.preferences.models import Preferences
from marmotte.status.utils.mic_incidents import MicIncidentTracker

NOW = datetime(2026, 11, 30, 14, 32, 45, tzinfo=UTC)
"""The instant given to ``start_boot``; 30 s later is in the next minute, so a text written from it shows the minute."""

LOGGER = "marmotte.modes"
"""The logger the start-up writes to, and the ones below it."""

BROKEN_MICS = [MicStatus.SILENT, MicStatus.TEST_FAILED, MicStatus.UNKNOWN]
"""Every state of the micro that is not ``ok``."""


@pytest.fixture(autouse=True)
def recipient() -> None:
    """A phone that receives the alerts and has a valid subscription: the notifications have somewhere to go."""
    make_phone("iPhone")


@pytest.mark.django_db
class TestStartBoot:
    def test_first_boot_goes_to_setup(self) -> None:
        """At the very first start, nothing is in service: the babyphone is in setup and nothing is queued."""
        # GIVEN
        set_mode_state(boot_id="")
        boot = BootReading("b", 20.0)
        # WHEN
        state = start_boot(boot, MicStatus.OK, now=NOW)
        # THEN
        saved = ModeState.load()
        assert state.pk == saved.pk
        assert saved.boot_id == "b"
        assert saved.service == Service.NONE
        assert effective_mode(saved.snapshot(), boot) == Mode.SETUP
        assert Notification.objects.count() == 0

    def test_resumes_sieste_with_countdown(self) -> None:
        """A Sieste in service starts again with a countdown from the setting, and the parents are told when it ends."""
        # GIVEN
        set_mode_state(Service.SIESTE, boot_id="old", countdown_ends_at_s=5000.0, countdown_s=99)
        Preferences.objects.update(countdown_s=30)
        boot = BootReading("b", 20.0)
        # WHEN
        start_boot(boot, MicStatus.OK, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.service == Service.SIESTE
        assert saved.boot_id == "b"
        assert saved.countdown_s == 30
        assert saved.countdown_ends_at_s == 50.0
        assert saved.mic_failure_notified is False
        assert effective_mode(saved.snapshot(), boot) == Mode.COUNTDOWN
        assert queued_kinds() == [NotificationKind.SIESTE_RESUMED]
        notification = Notification.objects.get()
        assert notification.event_at == NOW + timedelta(seconds=30)
        end_time = timezone.localtime(NOW + timedelta(seconds=30)).strftime("%H:%M")
        assert notification.body == f"Sieste reprise, alertes actives à {end_time}"

    def test_late_boot_keeps_sieste(self) -> None:
        """A web that starts late does not put an already resumed Sieste back in a countdown."""
        # GIVEN
        set_mode_state(Service.SIESTE, boot_id="old", countdown_ends_at_s=5000.0)
        Preferences.objects.update(countdown_s=30)
        boot = BootReading("b", 200.0)
        # WHEN
        start_boot(boot, MicStatus.OK, now=NOW)
        # THEN
        # The end is 120 + 30 = 150 s after the boot, so it is over at 200 s: the detection already resumed alone.
        saved = ModeState.load()
        assert saved.countdown_ends_at_s == 150.0
        assert effective_mode(saved.snapshot(), boot) == Mode.SIESTE
        assert queued_kinds() == [NotificationKind.SIESTE_RESUMED]
        # The alerts are already active: the text gives the instant of the start-up, not a time in the past.
        assert Notification.objects.get().event_at == NOW

    def test_late_boot_caps_with_the_launch_countdown_kept_in_the_row(self) -> None:
        """The cap is the countdown the detection used (the row's), not the setting: no countdown after its resume."""
        # GIVEN
        # Launched with 10 s while the setting is 30 s: the detection resumes the Sieste alone at 120 + 10 = 130 s.
        set_mode_state(Service.SIESTE, boot_id="old", countdown_ends_at_s=5000.0, countdown_s=10)
        Preferences.objects.update(countdown_s=30)
        boot = BootReading("b", 140.0)
        assert effective_mode(ModeState.load().snapshot(), boot) == Mode.SIESTE
        # WHEN
        start_boot(boot, MicStatus.OK, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.countdown_ends_at_s == 130.0
        assert effective_mode(saved.snapshot(), boot) == Mode.SIESTE
        # The next reboot starts again from the setting, not from the old launch.
        assert saved.countdown_s == 30
        assert queued_kinds() == [NotificationKind.SIESTE_RESUMED]
        assert Notification.objects.get().event_at == NOW

    @pytest.mark.parametrize("mic", BROKEN_MICS)
    def test_resumes_sieste_with_failed_micro(self, mic: MicStatus) -> None:
        """With a micro that does not work, the Sieste resumes but only « Micro en panne » is sent, and it is noted."""
        # GIVEN
        set_mode_state(Service.SIESTE, boot_id="old", countdown_ends_at_s=5000.0)
        boot = BootReading("b", 20.0)
        # WHEN
        start_boot(boot, mic, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.service == Service.SIESTE
        assert saved.countdown_ends_at_s == 50.0
        assert effective_mode(saved.snapshot(), boot) == Mode.COUNTDOWN
        assert saved.mic_failure_notified is True
        assert queued_kinds() == [NotificationKind.MIC_FAILED]
        assert Notification.objects.get().event_at == NOW

    def test_resumes_silent(self) -> None:
        """The silent watch resumes at once, with « Babyphone démarré en Surveillance » and no countdown."""
        # GIVEN
        set_mode_state(Service.SILENT, boot_id="old")
        boot = BootReading("b", 20.0)
        # WHEN
        start_boot(boot, MicStatus.OK, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.service == Service.SILENT
        assert saved.boot_id == "b"
        assert saved.countdown_ends_at_s is None
        assert saved.mic_failure_notified is False
        assert effective_mode(saved.snapshot(), boot) == Mode.SILENT
        assert queued_kinds() == [NotificationKind.SILENT_RESUMED]
        assert Notification.objects.get().event_at == NOW

    @pytest.mark.parametrize("mic", BROKEN_MICS)
    def test_resumes_silent_with_failed_micro(self, mic: MicStatus) -> None:
        """With a micro that does not work, « Micro en panne » follows « Babyphone démarré en Surveillance »."""
        # GIVEN
        set_mode_state(Service.SILENT, boot_id="old")
        # WHEN
        start_boot(BootReading("b", 20.0), mic, now=NOW)
        # THEN
        assert ModeState.load().mic_failure_notified is True
        # The queue gives no order between two notifications of the same instant, so the kinds are compared sorted.
        assert queued_kinds() == sorted([NotificationKind.SILENT_RESUMED, NotificationKind.MIC_FAILED])

    @pytest.mark.parametrize("mic", [MicStatus.OK, MicStatus.SILENT])
    @pytest.mark.parametrize("service", [Service.SIESTE, Service.SILENT])
    def test_during_maintenance_queues_nothing(self, service: Service, mic: MicStatus) -> None:
        """The update owns the moment: no « reprise » message, even for a failed micro, but the start-up is done."""
        # GIVEN
        set_mode_state(service, boot_id="old", countdown_ends_at_s=5000.0, maintenance=True, mic_failure_notified=True)
        boot = BootReading("b", 20.0)
        # WHEN
        start_boot(boot, mic, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.boot_id == "b"
        assert saved.maintenance is True
        assert effective_mode(saved.snapshot(), boot) == Mode.MAINTENANCE
        assert Notification.objects.count() == 0
        # The flag is cleared with the new boot and left so: nothing was told, the loop of the web tells a failure.
        assert saved.mic_failure_notified is False
        # Once the update is over, the mode is the one the parents launched.
        saved.maintenance = False
        assert effective_mode(saved.snapshot(), boot) == (Mode.COUNTDOWN if service == Service.SIESTE else Mode.SILENT)

    @pytest.mark.parametrize(
        ("service", "mic", "maintenance", "line"),
        [
            (Service.NONE, MicStatus.OK, False, "service=none resumed=False mic=ok maintenance=False"),
            (Service.SIESTE, MicStatus.OK, False, "service=sieste resumed=True mic=ok maintenance=False"),
            (Service.SILENT, MicStatus.SILENT, False, "service=silent resumed=True mic=silent maintenance=False"),
            (Service.SILENT, MicStatus.OK, True, "service=silent resumed=True mic=ok maintenance=True"),
        ],
    )
    def test_logs_the_start_up_in_one_line(
        self, service: Service, mic: MicStatus, maintenance: bool, line: str, caplog: pytest.LogCaptureFixture
    ) -> None:
        """A start-up for a new boot writes one INFO line: the service, whether it resumes, the micro, the update."""
        # GIVEN
        set_mode_state(service, boot_id="old", countdown_ends_at_s=5000.0, maintenance=maintenance)
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            start_boot(BootReading("b", 20.0), mic, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, f"Start-up done: {line}")]

    def test_done_start_up_logs_nothing(self, caplog: pytest.LogCaptureFixture) -> None:
        """Once the start-up of a boot is done, calling again writes no line: the start-up is not an event twice."""
        # GIVEN
        set_mode_state(Service.SILENT, boot_id="b")
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            start_boot(BootReading("b", 25.0), MicStatus.OK, now=NOW)
        # THEN
        assert log_lines(caplog, LOGGER) == []

    def test_same_boot_twice_does_nothing(self) -> None:
        """Once the start-up of a boot is done, calling again writes nothing and sends nothing."""
        # GIVEN
        set_mode_state(Service.SILENT, boot_id="old")
        boot = BootReading("b", 20.0)
        start_boot(boot, MicStatus.SILENT, now=NOW)
        after_first = ModeState.load()
        # WHEN
        again = start_boot(BootReading("b", 25.0), MicStatus.OK, now=NOW + timedelta(seconds=5))
        # THEN
        assert again.snapshot() == after_first.snapshot()
        assert again.mic_failure_notified is True
        assert queued_kinds() == sorted([NotificationKind.SILENT_RESUMED, NotificationKind.MIC_FAILED])

    def test_done_start_up_keeps_the_countdown(self) -> None:
        """A Sieste launched in this boot is left alone: its countdown is not started again."""
        # GIVEN
        set_mode_state(Service.SIESTE, boot_id="b", countdown_ends_at_s=40.0, countdown_s=45)
        # WHEN
        start_boot(BootReading("b", 20.0), MicStatus.OK, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.countdown_ends_at_s == 40.0
        assert saved.countdown_s == 45
        assert Notification.objects.count() == 0

    def test_new_boot_without_service_clears_the_micro_flag(self) -> None:
        """A new boot is a new incident count: the flag of the old boot goes, and nothing is queued without service."""
        # GIVEN
        set_mode_state(boot_id="old", mic_failure_notified=True)
        boot = BootReading("b", 20.0)
        # WHEN
        start_boot(boot, MicStatus.SILENT, now=NOW)
        # THEN
        saved = ModeState.load()
        assert saved.boot_id == "b"
        assert saved.mic_failure_notified is False
        assert effective_mode(saved.snapshot(), boot) == Mode.SETUP
        assert Notification.objects.count() == 0

    def test_new_boot_clears_the_micro_flag_before_a_resume(self) -> None:
        """The flag of the old boot does not hide this boot's « Micro en panne »: it is cleared, then set again."""
        # GIVEN
        set_mode_state(Service.SILENT, boot_id="old", mic_failure_notified=True)
        # WHEN
        start_boot(BootReading("b", 20.0), MicStatus.SILENT, now=NOW)
        # THEN
        assert NotificationKind.MIC_FAILED in queued_kinds()

    def test_without_now_uses_the_clock(self) -> None:
        """Without ``now``, the notification is queued at the time of the day."""
        # GIVEN
        set_mode_state(Service.SILENT, boot_id="old")
        before = timezone.now()
        # WHEN
        start_boot(BootReading("b", 20.0), MicStatus.OK)
        # THEN
        notification = Notification.objects.get()
        assert before <= notification.created_at <= timezone.now()

    @pytest.mark.parametrize("mic", [MicStatus.UNKNOWN, MicStatus.SILENT, MicStatus.TEST_FAILED])
    @pytest.mark.parametrize("service", [Service.SIESTE, Service.SILENT])
    def test_without_detection_tells_the_detection_alone(self, service: Service, mic: MicStatus) -> None:
        """One message for one failure: « Détection en panne » replaces « Micro en panne », a failed test included."""
        # GIVEN
        set_mode_state(service, boot_id="old", countdown_ends_at_s=5000.0)
        failed_at = NOW - timedelta(minutes=2)
        # WHEN
        state = start_boot(BootReading("b", 130.0), mic, detection_failed_at=failed_at, now=NOW)
        # THEN
        kinds = [NotificationKind.DETECTION_FAILED]
        if service == Service.SILENT:
            kinds.append(NotificationKind.SILENT_RESUMED)
        assert queued_kinds() == sorted(kinds)
        assert Notification.objects.get(kind=NotificationKind.DETECTION_FAILED).event_at == failed_at
        assert ModeState.load().detection_notice == "failed"
        assert ModeState.load().mic_failure_notified is False
        # The next round of the web, with the detection still away, adds nothing about the micro.
        MicIncidentTracker().step(
            state, Mode.SILENT, MicStatus.TEST_FAILED, BootReading("b", 130.5), NOW, detection_running=False
        )
        assert queued_kinds() == sorted(kinds)

    @pytest.mark.parametrize("service", [Service.SIESTE, Service.SILENT])
    def test_with_a_silent_micro_tells_the_micro(self, service: Service) -> None:
        """The detection runs and the micro is silent: « Micro en panne », and no incident of the detection."""
        # GIVEN
        set_mode_state(service, boot_id="old", countdown_ends_at_s=5000.0)
        # WHEN
        start_boot(BootReading("b", 130.0), MicStatus.SILENT, detection_failed_at=None, now=NOW)
        # THEN
        assert NotificationKind.MIC_FAILED in queued_kinds()
        assert NotificationKind.DETECTION_FAILED not in queued_kinds()
        assert ModeState.load().detection_notice == "none"

    def test_new_boot_forgets_the_announced_failures(self) -> None:
        """The announcements belong to a boot: a new one starts with none."""
        # GIVEN
        set_mode_state(boot_id="old")
        ModeState.objects.update(detection_notice="failed", sending_notice="unstable", camera_notice="failed")
        # WHEN
        start_boot(BootReading("b", 20.0), MicStatus.OK, now=NOW)
        # THEN
        state = ModeState.load()
        assert (state.detection_notice, state.sending_notice, state.camera_notice) == ("none", "none", "none")
