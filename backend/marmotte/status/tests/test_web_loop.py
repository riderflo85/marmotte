import asyncio
import logging
from datetime import UTC
from datetime import datetime
from datetime import timedelta

import pytest
from django.db import OperationalError
from pytest_django import Settings

from marmotte.base.tests.log_lines import log_lines
from marmotte.common.boot import BootReading
from marmotte.common.enums import CameraStatus
from marmotte.common.enums import ComponentStatus
from marmotte.common.enums import DayNight
from marmotte.common.enums import FailureNotice
from marmotte.common.enums import MicStatus
from marmotte.common.enums import MicTestState
from marmotte.common.enums import NotificationKind
from marmotte.common.enums import Service
from marmotte.common.enums import WatchedPart
from marmotte.common.live_status import LIVE_STATUS_FILE_NAME
from marmotte.common.live_status import LiveStatus
from marmotte.common.round_status import ROUND_STATUS_FILE_NAME
from marmotte.common.round_status import write_round_status
from marmotte.live.tests.fakes import FakeGo2rtc
from marmotte.live.utils.camera_watch import CameraWatcher
from marmotte.live.utils.go2rtc import StreamInfo
from marmotte.modes.models import ModeState
from marmotte.modes.tests.factories import queued_kinds
from marmotte.modes.tests.factories import set_mode_state
from marmotte.modes.utils.actions import launch_sieste
from marmotte.modes.utils.actions import launch_silent
from marmotte.modes.utils.machine import STARTUP_MAX_S
from marmotte.notifications.models import Notification
from marmotte.notifications.tests.factories import make_phone
from marmotte.preferences.models import Preferences
from marmotte.status.runtime import WebRuntime
from marmotte.status.schemas import StateOut
from marmotte.status.tests.fakes import HOP_OFFSETS_S
from marmotte.status.tests.fakes import FakeBootClock
from marmotte.status.tests.fakes import FakeCameraProbe
from marmotte.status.tests.fakes import FakeIrCutFilter
from marmotte.status.tests.fakes import FakeProbe
from marmotte.status.tests.fakes import make_live
from marmotte.status.tests.fakes import make_runtime
from marmotte.status.tests.fakes import write_live
from marmotte.status.utils.failure_watch import FailureWatch
from marmotte.status.utils.failures import FAILED_AFTER_S
from marmotte.status.utils.state import current_state
from marmotte.status.utils.web_loop import WebLoop
from marmotte.status.utils.web_loop import is_ready

LOGGER = "marmotte.status"
"""The logger the loop writes to, and the ones below it."""

NOW = datetime(2026, 12, 2, 14, 32, 45, tzinfo=UTC)
"""The time of the day the loop reads: it only gives the time of the notifications."""


class Round:
    """A loop of the web on a runtime of doubles, and the way to run one round of it at a given uptime."""

    def __init__(
        self, settings: Settings, camera: FakeCameraProbe | None = None, network: FakeProbe | None = None
    ) -> None:
        self.settings = settings
        self.clock = FakeBootClock()
        self.ircut = FakeIrCutFilter()
        self.runtime: WebRuntime = make_runtime(self.clock, camera, network, ircut=self.ircut)
        self.loop = WebLoop(self.runtime, clock=lambda: NOW, monotonic=lambda: 1234.5)

    def run(
        self, uptime_s: float, live: LiveStatus | None = None, *, loop: WebLoop | None = None, sending: bool = True
    ) -> StateOut:
        """Set the boot clock to ``uptime_s``, write ``live`` (no file for ``None``), and run one round.

        With ``sending``, the notifications service has just succeeded a round; without it, its file is missing.
        """
        self.clock.uptime_s = uptime_s
        round_path = self.settings.RUN_DIR / ROUND_STATUS_FILE_NAME
        if sending:
            write_round_status(round_path, self.clock.read())
        else:
            round_path.unlink(missing_ok=True)
        if live is None:
            (self.settings.RUN_DIR / LIVE_STATUS_FILE_NAME).unlink(missing_ok=True)
        else:
            write_live(self.settings.RUN_DIR, live)
        return (self.loop if loop is None else loop).run_once()

    def run_healthy(self, uptime_s: float) -> StateOut:
        """Run a round with a detection that hears a real signal."""
        return self.run(uptime_s, make_live(uptime_s))

    def run_silent(self, uptime_s: float) -> StateOut:
        """Run a round with a detection that reports a silent micro."""
        return self.run(uptime_s, make_live(uptime_s, mic_silent=True))


@pytest.fixture
def rounds(settings: Settings) -> Round:
    """A loop of the web on doubles: the boot ``b``, camera and network ``ok``."""
    return Round(settings)


@pytest.fixture
def recipient() -> None:
    """A phone that receives the alerts and has a valid subscription: the notifications have somewhere to go."""
    make_phone("iPhone")


class TestIsReady:
    @pytest.mark.parametrize(
        ("mic", "camera", "network", "ready"),
        [
            (MicStatus.OK, CameraStatus.OK, ComponentStatus.OK, True),
            (MicStatus.UNKNOWN, CameraStatus.OK, ComponentStatus.OK, False),
            (MicStatus.SILENT, CameraStatus.OK, ComponentStatus.OK, False),
            (MicStatus.OK, CameraStatus.FAILED, ComponentStatus.OK, False),
            (MicStatus.OK, CameraStatus.OK, ComponentStatus.UNKNOWN, False),
            (MicStatus.OK, CameraStatus.OK, ComponentStatus.FAILED, False),
        ],
    )
    def test_needs_the_three_parts(
        self, mic: MicStatus, camera: CameraStatus, network: ComponentStatus, ready: bool
    ) -> None:
        """The babyphone is ready only when the micro, the camera and the network all work."""
        # WHEN / THEN
        assert is_ready(mic, camera, network) is ready

    def test_standby_camera_counts_as_ready(self) -> None:
        """A camera on demand is checked only when the live opens (D61): asleep, it does not hold the start-up back."""
        # WHEN / THEN
        assert is_ready(MicStatus.OK, CameraStatus.STANDBY, ComponentStatus.OK) is True

    def test_unknown_camera_is_not_ready(self) -> None:
        """A camera go2rtc has not shown yet is not ready: the start-up waits, up to two minutes."""
        # WHEN / THEN
        assert is_ready(MicStatus.OK, CameraStatus.UNKNOWN, ComponentStatus.OK) is False


@pytest.mark.django_db
@pytest.mark.usefixtures("recipient")
class TestStartUp:
    def test_waits_for_camera(self, settings: Settings) -> None:
        """The camera is not known yet and the two minutes are not over: the babyphone stays in ``starting``."""
        # GIVEN
        set_mode_state(boot_id="")
        rounds = Round(settings, camera=FakeCameraProbe(CameraStatus.UNKNOWN))
        # WHEN
        state = rounds.run_healthy(60.0)
        # THEN
        assert state.mode == "starting"
        assert ModeState.load().boot_id == ""

    def test_ready_before_two_minutes(self, rounds: Round) -> None:
        """The micro, the camera and the network work: the start-up is done at once, without waiting for two minutes."""
        # GIVEN
        set_mode_state(boot_id="")
        # WHEN
        state = rounds.run_healthy(40.0)
        # THEN
        assert state.mode == "setup"
        assert ModeState.load().boot_id == "b"

    def test_waits_for_network_then_gives_up(self, settings: Settings) -> None:
        """A failed network is waited for, but not beyond ``STARTUP_MAX_S``."""
        # GIVEN
        set_mode_state(boot_id="")
        rounds = Round(settings, network=FakeProbe(ComponentStatus.FAILED))
        # WHEN
        waiting = rounds.run_healthy(60.0)
        over = rounds.run_healthy(STARTUP_MAX_S)
        # THEN
        assert (waiting.mode, over.mode) == ("starting", "setup")

    def test_two_minutes_without_camera(self, settings: Settings) -> None:
        """After two minutes the babyphone stops waiting for the camera, which is shown as failed or unknown."""
        # GIVEN
        set_mode_state(boot_id="")
        rounds = Round(settings, camera=FakeCameraProbe(CameraStatus.UNKNOWN))
        # WHEN
        state = rounds.run_healthy(120.0)
        # THEN
        assert state.mode == "setup"
        assert state.camera.status == "unknown"
        assert ModeState.load().boot_id == "b"

    def test_two_minutes_without_detection(self, rounds: Round) -> None:
        """A detection that never came does not keep the babyphone in ``starting`` for ever."""
        # GIVEN
        set_mode_state(boot_id="")
        rounds.run(20.0, None)
        # WHEN
        state = rounds.run(120.0, None)
        # THEN
        assert state.mode == "setup"
        assert state.mic.status == "unknown"

    def test_resume_notifies_once(self, rounds: Round) -> None:
        """A Sieste in service before the reboot resumes with one « sieste reprise », however many rounds follow."""
        # GIVEN
        set_mode_state(Service.SIESTE, boot_id="old", countdown_ends_at_s=5000.0)
        # WHEN
        first = rounds.run_healthy(40.0)
        second = rounds.run_healthy(40.5)
        # THEN
        assert first.mode == "countdown"
        assert second.mode == "countdown"
        assert queued_kinds() == [NotificationKind.SIESTE_RESUMED]

    def test_start_up_logs_one_line_however_many_rounds_follow(
        self, rounds: Round, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The start-up of a boot writes its one line when it is done, and the rounds that follow write none."""
        # GIVEN
        set_mode_state(Service.SILENT, boot_id="old")
        # WHEN
        with caplog.at_level(logging.INFO, logger="marmotte"):
            rounds.run_healthy(40.0)
            rounds.run_healthy(40.5)
            rounds.run_healthy(41.0)
        # THEN
        assert log_lines(caplog, "marmotte.modes") == [
            (logging.INFO, "Start-up done: service=silent resumed=True mic=ok maintenance=False")
        ]

    def test_resume_with_a_dead_micro_notifies_the_failure_once(self, rounds: Round) -> None:
        """After two minutes with a silent micro, a resumed Sieste tells « Micro en panne » once, not the resume."""
        # GIVEN
        set_mode_state(Service.SIESTE, boot_id="old", countdown_ends_at_s=5000.0)
        # WHEN
        rounds.run_silent(120.0)
        rounds.run_silent(120.5)
        rounds.run_silent(121.0)
        # THEN
        assert queued_kinds() == [NotificationKind.MIC_FAILED]
        assert ModeState.load().mic_failure_notified is True

    def test_web_restart_in_same_boot_changes_nothing(self, rounds: Round) -> None:
        """A web service that restarts during the boot it already handled sends nothing and keeps the countdown."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=130.0, countdown_s=30)
        # WHEN
        state = rounds.run_healthy(100.0)
        restarted = rounds.run(100.5, make_live(100.5), loop=WebLoop(rounds.runtime, clock=lambda: NOW))
        # THEN
        assert state.mode == "countdown"
        assert restarted.mode == "countdown"
        assert Notification.objects.count() == 0
        assert ModeState.load().countdown_ends_at_s == 130.0


@pytest.mark.django_db
@pytest.mark.usefixtures("recipient")
class TestMicIncidents:
    def test_failure_in_sieste_notifies_once(self, rounds: Round) -> None:
        """A silent micro during the Sieste tells « Micro en panne » once, however many rounds follow."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        # WHEN
        rounds.run_silent(100.0)
        rounds.run_silent(100.5)
        state = rounds.run_silent(101.0)
        # THEN
        assert state.mic.status == "silent"
        assert queued_kinds() == [NotificationKind.MIC_FAILED]
        assert ModeState.load().mic_failure_notified is True

    def test_restored_after_five_seconds(self, rounds: Round) -> None:
        """After the failure, a micro that works for 4.9 s tells nothing; at 5.0 s, « Micro rétabli »."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0, mic_failure_notified=True)
        rounds.run_healthy(100.0)
        # WHEN
        rounds.run_healthy(104.9)
        before = queued_kinds()
        rounds.run_healthy(105.0)
        # THEN
        assert before == []
        assert queued_kinds() == [NotificationKind.MIC_RESTORED]
        assert ModeState.load().mic_failure_notified is False

    def test_restored_in_silent_mode(self, rounds: Round) -> None:
        """In the silent watch, the end of the failure says that the Sieste can be launched again."""
        # GIVEN
        set_mode_state(Service.SILENT, mic_failure_notified=True)
        rounds.run_healthy(100.0)
        # WHEN
        rounds.run_healthy(105.0)
        # THEN
        assert queued_kinds() == [NotificationKind.MIC_RESTORED_SILENT]

    def test_restored_after_end_of_service(self, rounds: Round) -> None:
        """The service ended during the failure: the end of the failure is still told, with the silent text."""
        # GIVEN
        set_mode_state(Service.NONE, mic_failure_notified=True)
        rounds.run_healthy(100.0)
        # WHEN
        rounds.run_healthy(105.0)
        # THEN
        assert queued_kinds() == [NotificationKind.MIC_RESTORED_SILENT]
        assert ModeState.load().mic_failure_notified is False

    def test_failure_in_setup_is_not_notified(self, rounds: Round) -> None:
        """Nothing is launched: a silent micro is shown in the app and nobody is told."""
        # GIVEN
        set_mode_state(Service.NONE)
        # WHEN
        rounds.run_silent(100.0)
        rounds.run_silent(100.5)
        # THEN
        assert queued_kinds() == []
        assert ModeState.load().mic_failure_notified is False

    def test_launch_silent_with_failed_micro_notifies(self, rounds: Round) -> None:
        """The silent watch launched with a micro already in failure tells « Micro en panne » right after."""
        # GIVEN
        set_mode_state(Service.NONE)
        rounds.run_silent(100.0)
        launch_silent(BootReading("b", 100.0), now=NOW)
        # WHEN
        rounds.run_silent(100.5)
        rounds.run_silent(101.0)
        # THEN
        assert queued_kinds() == [NotificationKind.MIC_FAILED, NotificationKind.SILENT_STARTED]

    def test_detection_restart_with_dead_micro_sends_no_restored(self, rounds: Round) -> None:
        """A detection that restarts on a dead micro never makes the micro ``ok``: « Micro rétabli » is not sent."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        rounds.run_silent(100.0)

        def restarted(uptime_s: float, listening_s: float) -> LiveStatus:
            """The file of a new detection process that listens for ``listening_s`` and hears nothing (-120 dBFS)."""
            return LiveStatus(
                pid=999,
                boot_id="b",
                uptime_s=uptime_s,
                listening_s=listening_s,
                level_db=-120.0,
                floor_db=-120.0,
                mic_silent=False,
                recent=tuple((uptime_s - offset_s, -120.0) for offset_s in HOP_OFFSETS_S),
            )

        # WHEN
        rounds.run(101.0, restarted(101.0, 0.5))
        rounds.run(105.0, restarted(105.0, 4.5))
        state = rounds.run(110.0, restarted(110.0, 9.0))
        # THEN
        assert state.mic.status == "unknown"
        assert queued_kinds() == [NotificationKind.MIC_FAILED]
        assert ModeState.load().mic_failure_notified is True

    def test_no_duplicate_after_web_restart(self, rounds: Round) -> None:
        """The incident is already notified in the database: a web service that restarts does not tell it again."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0, mic_failure_notified=True)
        # WHEN
        rounds.run_silent(100.0)
        rounds.run(100.5, make_live(100.5, mic_silent=True), loop=WebLoop(rounds.runtime, clock=lambda: NOW))
        # THEN
        assert queued_kinds() == []


@pytest.mark.django_db
@pytest.mark.usefixtures("recipient")
class TestMicTestInLoop:
    def test_failed_test_marks_micro_failed(self, rounds: Round) -> None:
        """A noise test that ends without a loud enough hop puts the micro out of order, and the state says so."""
        # GIVEN
        set_mode_state(Service.NONE)
        quiet = make_live(100.0, level_db=-58.0, floor_db=-60.0)
        rounds.run(100.0, quiet)
        rounds.runtime.tester.start(quiet, BootReading("b", 100.0))
        # WHEN
        state = rounds.run(105.0, make_live(105.0, level_db=-58.0, floor_db=-60.0))
        # THEN
        assert ModeState.load().mic_test_failed is True
        assert state.mic_test.state == "failed"
        assert state.mic.status == "test_failed"

    def test_passed_test_clears_flag(self, rounds: Round) -> None:
        """A noise test that succeeds puts the micro back in order, and the state says so."""
        # GIVEN
        set_mode_state(Service.NONE)
        ModeState.objects.update(mic_test_failed=True)
        loud = make_live(100.0, level_db=-40.0, floor_db=-60.0)
        rounds.run(100.0, loud)
        rounds.runtime.tester.start(loud, BootReading("b", 100.0))
        # WHEN
        state = rounds.run(105.0, make_live(105.0, level_db=-40.0, floor_db=-60.0))
        # THEN
        assert ModeState.load().mic_test_failed is False
        assert state.mic_test.state == "passed"
        assert state.mic.status == "ok"

    def test_unavailable_test_changes_nothing(self, rounds: Round) -> None:
        """A test that could not be judged (the detection restarted) leaves the micro as it was."""
        # GIVEN
        set_mode_state(Service.NONE)
        ModeState.objects.update(mic_test_failed=True)
        loud = make_live(100.0)
        rounds.run(100.0, loud)
        rounds.runtime.tester.start(loud, BootReading("b", 100.0))
        # WHEN
        state = rounds.run(102.0, make_live(102.0, pid=4321))
        # THEN
        assert state.mic_test.state == MicTestState.UNAVAILABLE
        assert ModeState.load().mic_test_failed is True

    def test_failed_test_logs_a_warning_once(self, rounds: Round, caplog: pytest.LogCaptureFixture) -> None:
        """A failed test writes one WARNING line (the micro is out of order until a passing test), and no more."""
        # GIVEN
        set_mode_state(Service.NONE)
        quiet = make_live(100.0, level_db=-58.0, floor_db=-60.0)
        rounds.run(100.0, quiet)
        rounds.runtime.tester.start(quiet, BootReading("b", 100.0))
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            rounds.run(105.0, make_live(105.0, level_db=-58.0, floor_db=-60.0))
            rounds.run(105.5, make_live(105.5, level_db=-58.0, floor_db=-60.0))
        # THEN
        assert log_lines(caplog, LOGGER) == [
            (logging.WARNING, "Noise test failed: the micro is out of order until a passing test")
        ]

    def test_passed_test_logs_an_info_line(self, rounds: Round, caplog: pytest.LogCaptureFixture) -> None:
        """A passed test writes one INFO line."""
        # GIVEN
        set_mode_state(Service.NONE)
        ModeState.objects.update(mic_test_failed=True)
        loud = make_live(100.0, level_db=-40.0, floor_db=-60.0)
        rounds.run(100.0, loud)
        rounds.runtime.tester.start(loud, BootReading("b", 100.0))
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            rounds.run(105.0, make_live(105.0, level_db=-40.0, floor_db=-60.0))
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, "Noise test passed")]

    def test_unavailable_test_logs_an_info_line(self, rounds: Round, caplog: pytest.LogCaptureFixture) -> None:
        """A test that could not be judged writes one INFO line, not a warning: nothing was changed."""
        # GIVEN
        set_mode_state(Service.NONE)
        loud = make_live(100.0)
        rounds.run(100.0, loud)
        rounds.runtime.tester.start(loud, BootReading("b", 100.0))
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            rounds.run(102.0, make_live(102.0, pid=4321))
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, "Noise test unavailable: it could not be judged")]

    def test_failed_test_in_service_notifies_the_failure(self, rounds: Round) -> None:
        """The failed test is a failure of the micro like any other: the same round tells « Micro en panne »."""
        # GIVEN
        set_mode_state(Service.SILENT)
        quiet = make_live(100.0, level_db=-58.0, floor_db=-60.0)
        rounds.run(100.0, quiet)
        rounds.runtime.tester.start(quiet, BootReading("b", 100.0))
        # WHEN
        rounds.run(105.0, make_live(105.0, level_db=-58.0, floor_db=-60.0))
        # THEN
        assert queued_kinds() == [NotificationKind.MIC_FAILED]


class ApiLikeProbe(FakeCameraProbe):
    """A probe that, when first asked, does what a request of the parents does: it launches the silent watch.

    The loop reads the camera after it read the row, so the launch falls between its read and its writes.
    """

    def __init__(self) -> None:
        super().__init__()
        self._launched = False

    def status(self) -> CameraStatus:
        if not self._launched:
            self._launched = True
            ModeState.objects.update(service=Service.SILENT.value, countdown_ends_at_s=None)
        return super().status()


@pytest.mark.django_db
@pytest.mark.usefixtures("recipient")
class TestCameraInLoop:
    def test_accepted_failure_is_cleared_when_camera_returns(self, settings: Settings) -> None:
        """The accepted failure stays while the camera is down, and is forgotten once it works again."""
        # GIVEN
        set_mode_state(Service.NONE)
        ModeState.objects.update(camera_failure_accepted=True)
        camera = FakeCameraProbe(CameraStatus.FAILED)
        rounds = Round(settings, camera=camera)
        # WHEN
        down = rounds.run_healthy(100.0)
        camera.value = CameraStatus.OK
        back = rounds.run_healthy(100.5)
        # THEN
        assert down.camera.failure_accepted is True
        assert back.camera.failure_accepted is False
        assert ModeState.load().camera_failure_accepted is False

    def test_accepted_failure_cleared_on_ok_not_on_standby(self, settings: Settings) -> None:
        """A camera that goes to standby is not back at work: the accepted failure is forgotten on ``ok`` only."""
        # GIVEN
        set_mode_state(Service.NONE)
        ModeState.objects.update(camera_failure_accepted=True)
        camera = FakeCameraProbe(CameraStatus.FAILED)
        rounds = Round(settings, camera=camera)
        rounds.run_healthy(100.0)
        # WHEN
        camera.value = CameraStatus.STANDBY
        asleep = rounds.run_healthy(100.5)
        camera.value = CameraStatus.OK
        back = rounds.run_healthy(101.0)
        # THEN
        assert asleep.camera.failure_accepted is True
        assert back.camera.failure_accepted is False

    def test_clearing_the_accepted_failure_logs_an_info_line_once(
        self, settings: Settings, caplog: pytest.LogCaptureFixture
    ) -> None:
        """The accepted failure forgotten because the camera is back writes one INFO line, not one per round."""
        # GIVEN
        set_mode_state(Service.NONE)
        ModeState.objects.update(camera_failure_accepted=True)
        camera = FakeCameraProbe(CameraStatus.FAILED)
        rounds = Round(settings, camera=camera)
        rounds.run_healthy(100.0)
        camera.value = CameraStatus.OK
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            rounds.run_healthy(100.5)
            rounds.run_healthy(101.0)
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, "Accepted camera failure cleared: the camera is back")]

    def test_change_made_through_the_api_during_a_round_is_kept(self, settings: Settings) -> None:
        """The loop writes only its own fields: a launch made since it read the row is not written over."""
        # GIVEN: the row read by the loop says nothing is launched and the camera failure is accepted
        set_mode_state(Service.NONE)
        ModeState.objects.update(camera_failure_accepted=True)
        rounds = Round(settings, camera=ApiLikeProbe())
        # WHEN
        rounds.run_healthy(100.0)
        # THEN
        saved = ModeState.load()
        assert saved.camera_failure_accepted is False
        assert saved.service == Service.SILENT


def set_day_night(day_night: DayNight) -> None:
    """Save the choice of the parents between day and night, as a request to the API does."""
    Preferences.objects.update(day_night=day_night.value)


@pytest.mark.django_db
@pytest.mark.usefixtures("recipient")
class TestDayNightInLoop:
    @pytest.mark.parametrize("choice", [DayNight.DAY, DayNight.NIGHT])
    def test_applies_saved_choice_at_first_round(self, rounds: Round, choice: DayNight) -> None:
        """The position is unknown when the web starts: the first round sets the saved choice, ``day`` included."""
        # GIVEN
        set_mode_state(Service.NONE)
        set_day_night(choice)
        # WHEN
        rounds.run_healthy(100.0)
        # THEN
        assert rounds.ircut.applied == [choice]
        assert rounds.runtime.applied_day_night == choice

    def test_applies_only_on_change(self, rounds: Round) -> None:
        """Three rounds with the same choice call the filter once; a new choice calls it once more."""
        # GIVEN
        set_mode_state(Service.NONE)
        # WHEN
        rounds.run_healthy(100.0)
        rounds.run_healthy(100.5)
        rounds.run_healthy(101.0)
        once = list(rounds.ircut.applied)
        set_day_night(DayNight.NIGHT)
        rounds.run_healthy(101.5)
        rounds.run_healthy(102.0)
        # THEN
        assert once == [DayNight.DAY]
        assert rounds.ircut.applied == [DayNight.DAY, DayNight.NIGHT]
        assert rounds.runtime.applied_day_night == DayNight.NIGHT

    def test_writes_one_info_line_per_change(self, rounds: Round, caplog: pytest.LogCaptureFixture) -> None:
        """A position set is told in one INFO line; the rounds that change nothing tell nothing."""
        # GIVEN
        set_mode_state(Service.NONE)
        set_day_night(DayNight.NIGHT)
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            rounds.run_healthy(100.0)
            rounds.run_healthy(100.5)
        # THEN
        assert log_lines(caplog, LOGGER) == [(logging.INFO, "IR-cut filter set to night")]

    def test_retries_after_failure(self, rounds: Round) -> None:
        """A position that could not be set is not taken as applied: the next round tries again."""
        # GIVEN
        set_mode_state(Service.NONE)
        set_day_night(DayNight.NIGHT)
        rounds.ircut.fail_next = True
        # WHEN
        rounds.run_healthy(100.0)
        failed = (list(rounds.ircut.applied), rounds.runtime.applied_day_night)
        rounds.run_healthy(100.5)
        # THEN
        assert failed == ([], None)
        assert rounds.ircut.applied == [DayNight.NIGHT]
        assert rounds.runtime.applied_day_night == DayNight.NIGHT

    def test_ircut_failure_does_not_stop_the_round(self, rounds: Round, caplog: pytest.LogCaptureFixture) -> None:
        """A filter that fails does not stop the round: the state is built, the micro is followed, one ERROR line."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        # WHEN
        with caplog.at_level(logging.INFO, logger=LOGGER):
            rounds.ircut.fail_next = True
            first = rounds.run_silent(100.0)
            rounds.ircut.fail_next = True
            second = rounds.run_silent(100.5)
        # THEN
        assert rounds.runtime.latest_state is second
        assert (first.mic.status, second.mic.status) == ("silent", "silent")
        assert queued_kinds() == [NotificationKind.MIC_FAILED]
        assert [(level, message) for level, message in log_lines(caplog, LOGGER) if level == logging.ERROR] == [
            (logging.ERROR, "IR-cut filter could not be set to day: pinctrl failed")
        ]
        assert rounds.runtime.applied_day_night is None

    def test_failure_is_logged_again_after_a_minute(self, rounds: Round, caplog: pytest.LogCaptureFixture) -> None:
        """A filter that keeps failing writes one ERROR line a minute, not one per round."""
        # GIVEN
        set_mode_state(Service.NONE)
        seconds = [1000.0]
        loop = WebLoop(rounds.runtime, clock=lambda: NOW, monotonic=lambda: seconds[0])
        # WHEN
        with caplog.at_level(logging.ERROR, logger=LOGGER):
            for at_s in (1000.0, 1030.0, 1059.0, 1060.0, 1061.0):
                seconds[0] = at_s
                rounds.ircut.fail_next = True
                rounds.run(100.0, make_live(100.0), loop=loop)
        # THEN
        assert len(log_lines(caplog, LOGGER)) == 2


@pytest.mark.django_db
@pytest.mark.usefixtures("recipient")
class TestRunOnce:
    def test_stores_latest_state(self, rounds: Round) -> None:
        """The state of the round is returned and kept, with the instant it was built, for the event stream."""
        # GIVEN
        set_mode_state(Service.NONE)
        # WHEN
        state = rounds.run_healthy(100.0)
        # THEN
        assert rounds.runtime.latest_state is state
        assert rounds.runtime.latest_at_s == 1234.5
        assert state.mode == "setup"

    @pytest.mark.parametrize("service", [Service.NONE, Service.SIESTE, Service.SILENT])
    def test_steady_rounds_write_nothing(
        self, rounds: Round, service: Service, caplog: pytest.LogCaptureFixture
    ) -> None:
        """Rounds with nothing to do leave the row, the queue and the log as they were: the changes are in RAM."""
        # GIVEN
        # The start-up is done, the micro works, the camera and the network are ok: nothing is owed at any round.
        set_mode_state(service, countdown_ends_at_s=5.0 if service == Service.SIESTE else None)
        before = ModeState.objects.values().get()
        # The first round of a web service sets the position of the IR-cut filter, and tells it: the one thing it owes.
        rounds.run_healthy(99.5)
        # WHEN
        with caplog.at_level(logging.INFO, logger="marmotte"):
            for index in range(20):
                rounds.run_healthy(100.0 + index * 0.5)
        # THEN
        assert ModeState.objects.values().get() == before
        assert Notification.objects.count() == 0
        assert log_lines(caplog, "marmotte.status") == []
        assert log_lines(caplog, "marmotte.modes") == []


def run_seconds(
    rounds: Round, start_s: int, end_s: int, *, detection_from_s: float = 0, sending_from_s: float = 0
) -> None:
    """Run one round a second from ``start_s`` to ``end_s`` excluded, each part running from its instant on."""
    for at_s in range(start_s, end_s):
        live = make_live(at_s) if at_s >= detection_from_s else None
        rounds.run(at_s, live, sending=at_s >= sending_from_s)


def restart_web(rounds: Round) -> None:
    """A web service that restarts: its memory is gone, the database stays."""
    rounds.runtime.failures = FailureWatch()
    rounds.loop = WebLoop(rounds.runtime, clock=lambda: NOW, monotonic=lambda: 1234.5)


AWAY = float("inf")
"""As ``detection_from_s`` or ``sending_from_s``: the part never runs."""


@pytest.mark.django_db
@pytest.mark.usefixtures("recipient")
class TestFailuresInLoop:
    def test_a_frozen_image_after_a_web_restart_is_not_a_return(self, rounds: Round) -> None:
        """The first byte count a new web reads is no image: « Caméra rétablie » waits for a real one."""
        # GIVEN: a camera on demand, watched, whose image freezes at 220 s; then told in failure
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        go2rtc = FakeGo2rtc(preload=False)

        async def on_demand() -> bool:
            return True

        def new_watcher() -> CameraWatcher:
            watcher = CameraWatcher(go2rtc, on_demand, monotonic=lambda: rounds.clock.uptime_s)
            rounds.runtime.camera = watcher
            return watcher

        def watch(start_s: int, end_s: int, *, viewers: int, frozen_at: int | None = None) -> None:
            for at_s in range(start_s, end_s):
                video_bytes = 1000 * (at_s if frozen_at is None else frozen_at)
                go2rtc.info = StreamInfo(exists=True, video_running=True, video_bytes=video_bytes, viewers=viewers)
                rounds.clock.uptime_s = at_s
                asyncio.run(watcher.tick())
                rounds.run_healthy(at_s)

        watcher = new_watcher()
        watch(180, 220, viewers=1)
        watch(220, 270, viewers=1, frozen_at=219)
        assert queued_kinds() == [NotificationKind.CAMERA_FAILED]
        # WHEN: the web restarts, and the parent leaves four seconds later
        restart_web(rounds)
        watcher = new_watcher()
        watch(270, 274, viewers=1, frozen_at=219)
        watch(274, 400, viewers=0, frozen_at=219)
        before = queued_kinds()
        watch(400, 410, viewers=1)
        # THEN
        assert before == [NotificationKind.CAMERA_FAILED]
        assert queued_kinds() == [NotificationKind.CAMERA_FAILED, NotificationKind.CAMERA_RESTORED]

    def test_a_deploy_rings_nobody(self, rounds: Round) -> None:
        """Everything stops and comes back during a Sieste: nothing is queued."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        # WHEN
        run_seconds(rounds, 1000, 1120, detection_from_s=1020, sending_from_s=1025)
        # THEN
        assert queued_kinds() == []
        assert rounds.runtime.failures.last_repaired(1120.0) is None

    def test_time_of_a_failure_survives_a_clock_change(self, rounds: Round) -> None:
        """The time of the message is now less the duration on the boot clock, not a time noted at the start."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        day = [NOW]
        rounds.loop = WebLoop(rounds.runtime, clock=lambda: day[0])
        run_seconds(rounds, 1000, 1100)
        run_seconds(rounds, 1100, 1120, detection_from_s=AWAY)
        # WHEN
        day[0] = NOW + timedelta(hours=3)
        run_seconds(rounds, 1120, 1141, detection_from_s=AWAY)
        # THEN
        notification = Notification.objects.get()
        assert notification.kind == NotificationKind.DETECTION_FAILED
        assert notification.event_at == day[0] - timedelta(seconds=FAILED_AFTER_S)

    @pytest.mark.parametrize("service", [Service.NONE, Service.SIESTE])
    def test_failures_are_followed_when_the_base_refuses_writes(
        self, rounds: Round, service: Service, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A card that refuses writes fails every round at its first write: the failures are seen before it."""

        # GIVEN
        def refuse(*args: object, **kwargs: object) -> None:
            raise OperationalError("attempt to write a readonly database")

        monkeypatch.setattr("marmotte.status.utils.web_loop.start_boot", refuse)
        set_mode_state(service, boot_id="old")
        # WHEN
        for at_s in range(130, 180):
            with pytest.raises(OperationalError):
                rounds.run(at_s, make_live(at_s), sending=False)
        # THEN
        assert rounds.runtime.failures.warning(WatchedPart.SENDING) == FailureNotice.FAILED
        assert current_state(rounds.runtime).service == service

    def test_cold_start_in_surveillance_is_not_a_failure(self, rounds: Round) -> None:
        """A detection that takes more than a minute to load at the start is not a failure, nor a repair."""
        # GIVEN
        set_mode_state(Service.SILENT, boot_id="old")
        # WHEN
        run_seconds(rounds, 10, 75, detection_from_s=AWAY, sending_from_s=AWAY)
        failures = rounds.runtime.failures
        loading = (failures.status(WatchedPart.DETECTION), failures.status(WatchedPart.SENDING))
        run_seconds(rounds, 75, 200)
        # THEN
        assert loading == (ComponentStatus.UNKNOWN, ComponentStatus.UNKNOWN)
        assert failures.warning(WatchedPart.DETECTION) == FailureNotice.NONE
        assert failures.last_repaired(200.0) is None
        assert queued_kinds() == [NotificationKind.SILENT_RESUMED]

    def test_sending_is_unknown_while_the_boot_is_not_done(self, settings: Settings) -> None:
        """The detection is there but the start-up waits for the camera: an absent service is still loading."""
        # GIVEN
        set_mode_state(Service.SILENT, boot_id="old")
        rounds = Round(settings, camera=FakeCameraProbe(CameraStatus.UNKNOWN))
        # WHEN
        run_seconds(rounds, 10, 60, sending_from_s=AWAY)
        # THEN
        assert ModeState.load().boot_id == "old"
        assert rounds.runtime.failures.status(WatchedPart.SENDING) == ComponentStatus.UNKNOWN

    def test_surveillance_launched_during_the_start_is_not_a_failure(self, rounds: Round) -> None:
        """A launch marks the boot started while the detection still loads: still not a failure."""
        # GIVEN
        set_mode_state(Service.NONE, boot_id="old")
        run_seconds(rounds, 20, 45, detection_from_s=AWAY)
        launch_silent(BootReading("b", 45.0), now=NOW)
        # WHEN
        run_seconds(rounds, 45, 75, detection_from_s=AWAY)
        run_seconds(rounds, 75, 200)
        # THEN
        assert queued_kinds() == [NotificationKind.SILENT_STARTED]

    def test_a_deploy_during_the_start_rings_nobody(self, rounds: Round) -> None:
        """A Sieste kept across a deploy at the second minute: « Babyphone redémarré » alone."""
        self._check_late_web(rounds, 110)

    def test_a_web_back_hours_later_rings_nobody(self, rounds: Round) -> None:
        """A start-up never done, a web back after three hours: « Babyphone redémarré » alone."""
        self._check_late_web(rounds, 10800)

    def _check_late_web(self, rounds: Round, web_back_s: int) -> None:
        """A web that comes back past the start waits for the detection to come back, then for the micro to be known."""
        # GIVEN
        set_mode_state(Service.SIESTE, boot_id="old", countdown_ends_at_s=5000.0)
        back_s = web_back_s + 20
        run_seconds(rounds, web_back_s, back_s, detection_from_s=AWAY)
        # WHEN
        rounds.run(back_s, make_live(back_s, listening_s=0.0))
        waiting = ModeState.load().boot_id
        run_seconds(rounds, back_s + 2, back_s + 80)
        # THEN
        assert waiting == "old"
        assert queued_kinds() == [NotificationKind.SIESTE_RESUMED]

    def test_the_start_always_ends(self, rounds: Round) -> None:
        """A detection that stops before it can judge the micro does not hold the start-up for ever."""
        # GIVEN
        set_mode_state(Service.SIESTE, boot_id="old", countdown_ends_at_s=5000.0)

        def run_flapping(start_s: int, end_s: int) -> None:
            for at_s in range(start_s, end_s):
                running = (at_s - 200) % 20 == 10
                rounds.run(at_s, make_live(at_s, listening_s=0.5) if running else None)

        # WHEN
        run_flapping(200, 260)
        before = ModeState.load().boot_id
        run_flapping(260, 261)
        # THEN
        assert before == "old"
        assert ModeState.load().boot_id == "b"
        assert queued_kinds() == [NotificationKind.DETECTION_FAILED]
        # Away since the round at 251 s: the message gives that instant, not the one of the start-up.
        assert Notification.objects.get().event_at == NOW - timedelta(seconds=9)

    def test_failure_before_the_launch_is_told_at_the_launch(self, rounds: Round) -> None:
        """A failure that already lasts when the Surveillance is launched is told at once."""
        # GIVEN
        set_mode_state(Service.NONE)
        run_seconds(rounds, 100, 200, detection_from_s=AWAY)
        launch_silent(BootReading("b", 200.0), now=NOW)
        # WHEN
        rounds.run(200.0, None)
        # THEN
        assert queued_kinds() == [NotificationKind.DETECTION_FAILED, NotificationKind.SILENT_STARTED]

    def test_nothing_out_of_service(self, rounds: Round) -> None:
        """Nothing is launched: the failures are shown in the app, and nobody is told."""
        # GIVEN
        set_mode_state(Service.NONE)
        # WHEN
        run_seconds(rounds, 100, 200, detection_from_s=AWAY, sending_from_s=AWAY)
        # THEN
        assert queued_kinds() == []

    def test_nothing_in_maintenance(self, rounds: Round) -> None:
        """An update stops programs on purpose."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0, maintenance=True)
        # WHEN
        run_seconds(rounds, 100, 200, detection_from_s=AWAY, sending_from_s=AWAY)
        # THEN
        assert queued_kinds() == []

    def test_restart_of_the_web_tells_nothing_twice(self, rounds: Round) -> None:
        """What was announced is in the database."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        run_seconds(rounds, 100, 200, detection_from_s=AWAY)
        restart_web(rounds)
        # WHEN
        run_seconds(rounds, 200, 300, detection_from_s=AWAY)
        # THEN
        assert queued_kinds() == [NotificationKind.DETECTION_FAILED]

    def test_detection_back_with_a_silent_mic(self, rounds: Round) -> None:
        """« Micro en panne » takes over; « Détection rétablie » would say that the alerts work: it does not leave."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        run_seconds(rounds, 100, 180, detection_from_s=AWAY)
        Notification.objects.all().delete()
        # WHEN
        for at_s in range(180, 280):
            rounds.run_silent(at_s)
        # THEN
        assert queued_kinds() == [NotificationKind.MIC_FAILED]
        assert ModeState.load().detection_notice == "none"

    @pytest.mark.parametrize("service", [Service.SIESTE, Service.NONE])
    def test_detection_back_with_a_failed_noise_test(self, rounds: Round, service: Service) -> None:
        """In service « Micro en panne » alone; out of service nothing before a test succeeds."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0)
        run_seconds(rounds, 100, 180, detection_from_s=AWAY)
        Notification.objects.all().delete()
        ModeState.objects.update(mic_test_failed=True, service=service.value)
        # WHEN
        run_seconds(rounds, 180, 280)
        before = queued_kinds()
        ModeState.objects.update(mic_test_failed=False)
        run_seconds(rounds, 280, 282)
        # THEN
        if service == Service.SIESTE:
            assert before == [NotificationKind.MIC_FAILED]
        else:
            assert before == []
            assert queued_kinds() == [NotificationKind.DETECTION_RESTORED_SILENT]

    def test_mic_back_while_the_detection_is_unstable(self, rounds: Round) -> None:
        """« Micro rétabli » waits for the end of the incident of the detection."""
        # GIVEN
        set_mode_state(Service.SIESTE, countdown_ends_at_s=50.0, mic_failure_notified=True)
        ModeState.objects.update(detection_notice="unstable")
        # WHEN
        run_seconds(rounds, 100, 700)
        before = queued_kinds()
        run_seconds(rounds, 700, 703)
        # THEN
        assert before == []
        assert queued_kinds() == [NotificationKind.DETECTION_RESTORED, NotificationKind.MIC_RESTORED]

    def test_mic_is_told_before_the_sending_in_the_same_round(self, rounds: Round) -> None:
        """The message about the sending knows that « Micro en panne » has just been said."""
        # GIVEN: a silent micro and a sending down, with nothing launched
        set_mode_state(Service.NONE)
        for at_s in range(100, 200):
            rounds.run(at_s, make_live(at_s, mic_silent=True), sending=False)
        launch_silent(BootReading("b", 200.0), now=NOW)
        # WHEN
        rounds.run(200.0, make_live(200.0, mic_silent=True), sending=False)
        # THEN
        assert queued_kinds() == [
            NotificationKind.MIC_FAILED,
            NotificationKind.SENDING_FAILED_NO_ALERTS,
            NotificationKind.SILENT_STARTED,
        ]

    def test_a_launch_during_a_sieste_start_is_followed(self, rounds: Round) -> None:
        """The failure of a part is announced once the Sieste launched by hand is running and the start is over."""
        # GIVEN
        set_mode_state(Service.NONE, boot_id="old")
        rounds.run_healthy(20.0)
        launch_sieste(BootReading("b", 20.5), MicStatus.OK, now=NOW)
        Notification.objects.all().delete()
        # WHEN
        run_seconds(rounds, 21, 120, sending_from_s=AWAY)
        # THEN
        assert queued_kinds() == [NotificationKind.SENDING_FAILED]
