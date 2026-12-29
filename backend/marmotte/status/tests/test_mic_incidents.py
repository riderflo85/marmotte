import logging
from datetime import UTC
from datetime import datetime

import pytest

from marmotte.base.tests.log_lines import log_lines
from marmotte.common.boot import BootReading
from marmotte.common.enums import MicStatus
from marmotte.common.enums import Mode
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import Service
from marmotte.modes.models import ModeState
from marmotte.modes.tests.factories import queued_kinds
from marmotte.modes.tests.factories import set_mode_state
from marmotte.notifications.models import Notification
from marmotte.notifications.tests.factories import make_phone
from marmotte.status.utils.mic_incidents import MIC_BACK_AFTER_S
from marmotte.status.utils.mic_incidents import MicIncidentTracker

NOW = datetime(2026, 12, 2, 14, 32, 45, tzinfo=UTC)
"""The instant given to ``step``: the time of the notifications it queues."""


LOGGER = "marmotte.status"
"""The logger the tracker writes to, and the ones below it."""


def boot_at(uptime_s: float, boot_id: str = "b") -> BootReading:
    """A reading of the boot clock."""
    return BootReading(boot_id=boot_id, uptime_s=uptime_s)


@pytest.fixture(autouse=True)
def recipient() -> None:
    """A phone that receives the alerts and has a valid subscription: the notifications have somewhere to go."""
    make_phone("iPhone")


@pytest.mark.django_db
class TestMicIncidentTrackerFailure:
    def test_failure_in_service_notifies_once(self) -> None:
        """A failure in service queues « Micro en panne » with the time of the round, and no second one follows."""
        # GIVEN
        state = set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        tracker = MicIncidentTracker()
        # WHEN
        tracker.step(state, Mode.SIESTE, MicStatus.SILENT, boot_at(100.0), NOW, detection_running=True)
        tracker.step(state, Mode.SIESTE, MicStatus.SILENT, boot_at(100.5), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == [NotificationKind.MIC_FAILED]
        assert Notification.objects.get().event_at == NOW
        assert state.mic_failure_notified is True
        assert ModeState.load().mic_failure_notified is True

    def test_failure_logs_a_warning_once(self, caplog: pytest.LogCaptureFixture) -> None:
        """The failure told writes one WARNING line with the micro status, and the rounds that follow write none."""
        # GIVEN
        state = set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        tracker = MicIncidentTracker()
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            tracker.step(state, Mode.SIESTE, MicStatus.SILENT, boot_at(100.0), NOW, detection_running=True)
            tracker.step(state, Mode.SIESTE, MicStatus.SILENT, boot_at(100.5), NOW, detection_running=True)
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.WARNING, "Mic failure queued: mic=silent")]

    def test_nothing_told_logs_nothing(self, caplog: pytest.LogCaptureFixture) -> None:
        """An incident already told (by another writer, since the row was read) is not an event: no line."""
        # GIVEN
        state = set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        ModeState.objects.update(mic_failure_notified=True)
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            MicIncidentTracker().step(state, Mode.SIESTE, MicStatus.SILENT, boot_at(100.0), NOW, detection_running=True)
        # THEN
        assert log_lines(caplog, LOGGER) == []

    @pytest.mark.parametrize("mic", [MicStatus.SILENT, MicStatus.TEST_FAILED])
    def test_both_failures_count(self, mic: MicStatus) -> None:
        """A silent micro and a failed noise test are failures."""
        # GIVEN
        state = set_mode_state(Service.SILENT)
        # WHEN
        MicIncidentTracker().step(state, Mode.SILENT, mic, boot_at(100.0), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == [NotificationKind.MIC_FAILED]

    @pytest.mark.parametrize("mic", [MicStatus.UNKNOWN, MicStatus.OK])
    def test_unknown_and_ok_are_not_failures(self, mic: MicStatus) -> None:
        """A micro that is being checked, or that works, is not a failure."""
        # GIVEN
        state = set_mode_state(Service.SILENT)
        # WHEN
        MicIncidentTracker().step(state, Mode.SILENT, mic, boot_at(100.0), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == []
        assert ModeState.load().mic_failure_notified is False

    def test_nothing_out_of_service(self) -> None:
        """Nothing is launched: a failure is shown in the app, and nobody is told."""
        # GIVEN
        state = set_mode_state(Service.NONE)
        # WHEN
        MicIncidentTracker().step(state, Mode.SETUP, MicStatus.SILENT, boot_at(100.0), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == []
        assert ModeState.load().mic_failure_notified is False

    def test_nothing_while_starting(self) -> None:
        """While the mode is ``starting`` nothing is sent: the start-up tells it, without a pair of messages."""
        # GIVEN
        state = set_mode_state(Service.SILENT, boot_id="old")
        # WHEN
        MicIncidentTracker().step(state, Mode.STARTING, MicStatus.SILENT, boot_at(100.0), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == []

    def test_nothing_before_the_start_up_of_this_boot(self) -> None:
        """A boot the web has not handled yet is left to the start-up, even if the mode is not ``starting``."""
        # GIVEN: silent resumes at once (D106), so its mode is not ``starting``, but the start-up is not done
        state = set_mode_state(Service.SILENT, boot_id="old")
        # WHEN
        MicIncidentTracker().step(state, Mode.SILENT, MicStatus.SILENT, boot_at(100.0), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == []
        assert ModeState.load().mic_failure_notified is False

    def test_no_duplicate_after_web_restart(self) -> None:
        """The flag is in the database: a new tracker, after a web restart, does not tell the same incident again."""
        # GIVEN
        state = set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0, mic_failure_notified=True)
        # WHEN
        MicIncidentTracker().step(state, Mode.SIESTE, MicStatus.SILENT, boot_at(100.0), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == []

    def test_stale_flag_does_not_send_twice(self) -> None:
        """Another writer told the incident since the row was read: the flag is read again, and nothing is sent."""
        # GIVEN
        state = set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        ModeState.objects.update(mic_failure_notified=True)
        # WHEN
        MicIncidentTracker().step(state, Mode.SIESTE, MicStatus.SILENT, boot_at(100.0), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == []
        assert state.mic_failure_notified is True

    def test_service_ended_since_the_read_sends_nothing(self) -> None:
        """The parents ended the service since the row was read: a failure out of service is not sent."""
        # GIVEN
        state = set_mode_state(Service.SILENT)
        ModeState.objects.update(service=Service.NONE.value)
        # WHEN
        MicIncidentTracker().step(state, Mode.SILENT, MicStatus.SILENT, boot_at(100.0), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == []
        assert ModeState.load().mic_failure_notified is False

    def test_change_of_service_since_the_read_is_kept(self) -> None:
        """A launch made through the API since the row was read is not written over by the flag."""
        # GIVEN: the row read says Sieste, then the parents launch the silent watch
        state = set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        ModeState.objects.update(service=Service.SILENT.value, countdown_ends_at_s=None)
        # WHEN
        MicIncidentTracker().step(state, Mode.SIESTE, MicStatus.SILENT, boot_at(100.0), NOW, detection_running=True)
        # THEN
        saved = ModeState.load()
        assert saved.mic_failure_notified is True
        assert saved.service == Service.SILENT
        assert saved.countdown_ends_at_s is None


@pytest.mark.django_db
class TestMicIncidentTrackerRestore:
    def test_restored_after_five_seconds(self) -> None:
        """The micro must work for five seconds in a row: 4.9 s sends nothing, 5.0 s sends « Micro rétabli »."""
        # GIVEN
        state = set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0, mic_failure_notified=True)
        tracker = MicIncidentTracker()
        tracker.step(state, Mode.SIESTE, MicStatus.OK, boot_at(100.0), NOW, detection_running=True)
        # WHEN
        tracker.step(
            state, Mode.SIESTE, MicStatus.OK, boot_at(100.0 + MIC_BACK_AFTER_S - 0.1), NOW, detection_running=True
        )
        before = queued_kinds()
        tracker.step(state, Mode.SIESTE, MicStatus.OK, boot_at(100.0 + MIC_BACK_AFTER_S), NOW, detection_running=True)
        # THEN
        assert before == []
        assert queued_kinds() == [NotificationKind.MIC_RESTORED]
        assert state.mic_failure_notified is False
        assert ModeState.load().mic_failure_notified is False

    @pytest.mark.parametrize(
        ("service", "countdown_ends_at_s", "mode", "kind"),
        [
            (Service.SIESTE, 500.0, Mode.COUNTDOWN, NotificationKind.MIC_RESTORED),
            (Service.SIESTE, 50.0, Mode.SIESTE, NotificationKind.MIC_RESTORED),
            (Service.SILENT, None, Mode.SILENT, NotificationKind.MIC_RESTORED_SILENT),
            (Service.NONE, None, Mode.SETUP, NotificationKind.MIC_RESTORED_SILENT),
        ],
    )
    def test_text_follows_the_mode(
        self, service: Service, countdown_ends_at_s: float | None, mode: Mode, kind: NotificationKind
    ) -> None:
        """The text says « relance la sieste » unless the alerts are active or about to be (even out of service)."""
        # GIVEN
        state = set_mode_state(service, countdown_ends_at_s=countdown_ends_at_s, mic_failure_notified=True)
        tracker = MicIncidentTracker()
        tracker.step(state, mode, MicStatus.OK, boot_at(100.0), NOW, detection_running=True)
        # WHEN
        tracker.step(state, mode, MicStatus.OK, boot_at(105.0), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == [kind]

    @pytest.mark.parametrize(
        ("service", "countdown_ends_at_s", "mode", "text"),
        [
            (Service.SIESTE, 50.0, Mode.SIESTE, "sieste"),
            (Service.SILENT, None, Mode.SILENT, "silent"),
        ],
    )
    def test_restored_logs_which_text_was_queued(
        self,
        service: Service,
        countdown_ends_at_s: float | None,
        mode: Mode,
        text: str,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The return of the micro writes one INFO line that says which text was queued, once."""
        # GIVEN
        state = set_mode_state(service, countdown_ends_at_s=countdown_ends_at_s, mic_failure_notified=True)
        tracker = MicIncidentTracker()
        tracker.step(state, mode, MicStatus.OK, boot_at(100.0), NOW, detection_running=True)
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            tracker.step(state, mode, MicStatus.OK, boot_at(105.0), NOW, detection_running=True)
            tracker.step(state, mode, MicStatus.OK, boot_at(105.5), NOW, detection_running=True)
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, f"Mic restored queued: text={text}")]

    def test_interruption_restarts_the_count(self) -> None:
        """Any status other than ``ok`` restarts the five seconds, even the one of a micro that is being checked."""
        # GIVEN
        state = set_mode_state(Service.SILENT, mic_failure_notified=True)
        tracker = MicIncidentTracker()
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(100.0), NOW, detection_running=True)
        tracker.step(state, Mode.SILENT, MicStatus.UNKNOWN, boot_at(103.0), NOW, detection_running=True)
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(104.0), NOW, detection_running=True)
        # WHEN
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(108.9), NOW, detection_running=True)
        before = queued_kinds()
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(109.0), NOW, detection_running=True)
        # THEN
        assert before == []
        assert queued_kinds() == [NotificationKind.MIC_RESTORED_SILENT]

    def test_nothing_to_restore_without_incident(self) -> None:
        """A micro that works with no incident notified sends nothing, however long it works."""
        # GIVEN
        state = set_mode_state(Service.SILENT)
        tracker = MicIncidentTracker()
        # WHEN
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(100.0), NOW, detection_running=True)
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(200.0), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == []

    def test_count_does_not_cross_a_reboot(self) -> None:
        """The count is tied to its boot: the uptime of another boot is not compared with it."""
        # GIVEN
        state = set_mode_state(Service.SILENT, boot_id="c", mic_failure_notified=True)
        tracker = MicIncidentTracker()
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(100.0, boot_id="b"), NOW, detection_running=True)
        # WHEN
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(200.0, boot_id="c"), NOW, detection_running=True)
        before = queued_kinds()
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(205.0, boot_id="c"), NOW, detection_running=True)
        # THEN
        assert before == []
        assert queued_kinds() == [NotificationKind.MIC_RESTORED_SILENT]

    def test_stale_flag_does_not_send_twice(self) -> None:
        """Another writer already cleared the flag since the row was read: nothing is sent."""
        # GIVEN
        state = set_mode_state(Service.SILENT, mic_failure_notified=True)
        tracker = MicIncidentTracker()
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(100.0), NOW, detection_running=True)
        ModeState.objects.update(mic_failure_notified=False)
        # WHEN
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(105.0), NOW, detection_running=True)
        # THEN
        assert queued_kinds() == []
        assert state.mic_failure_notified is False

    def test_change_of_service_since_the_read_is_kept(self) -> None:
        """A launch made through the API since the row was read is not written over by the cleared flag."""
        # GIVEN
        state = set_mode_state(Service.NONE, mic_failure_notified=True)
        tracker = MicIncidentTracker()
        tracker.step(state, Mode.SETUP, MicStatus.OK, boot_at(100.0), NOW, detection_running=True)
        ModeState.objects.update(service=Service.SILENT.value)
        # WHEN
        tracker.step(state, Mode.SETUP, MicStatus.OK, boot_at(105.0), NOW, detection_running=True)
        # THEN
        saved = ModeState.load()
        assert saved.mic_failure_notified is False
        assert saved.service == Service.SILENT

    def test_failure_waits_for_the_detection(self) -> None:
        """A failed noise test is not told while the detection does not run: its own failure is the one to tell."""
        # GIVEN
        state = set_mode_state(Service.SILENT)
        tracker = MicIncidentTracker()
        # WHEN
        tracker.step(state, Mode.SILENT, MicStatus.TEST_FAILED, boot_at(100.0), NOW, detection_running=False)
        before = queued_kinds()
        tracker.step(state, Mode.SILENT, MicStatus.TEST_FAILED, boot_at(100.5), NOW, detection_running=True)
        # THEN
        assert before == []
        assert queued_kinds() == [NotificationKind.MIC_FAILED]

    @pytest.mark.parametrize(("running", "notice"), [(False, "none"), (True, "failed"), (True, "unstable")])
    def test_return_waits_for_the_detection(self, running: bool, notice: str) -> None:
        """« Micro rétabli » says the alerts work: it waits for a detection that runs and has no open incident."""
        # GIVEN
        state = set_mode_state(Service.SILENT, mic_failure_notified=True)
        state.detection_notice = notice
        tracker = MicIncidentTracker()
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(100.0), NOW, detection_running=running)
        # WHEN
        tracker.step(state, Mode.SILENT, MicStatus.OK, boot_at(110.0), NOW, detection_running=running)
        # THEN
        assert queued_kinds() == []
